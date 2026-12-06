from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ..config import DEFAULT_TIMEZONE
from ..database import get_db
from ..models import Task, User, UserSettings
from ..schemas import TaskIn, TaskUpdate, TaskOut
from ..auth import get_current_user
from ..agents import task_agent, conflict_agent
from ..services import notification_service
from ..timezone_utils import to_utc_naive, utc_now

router = APIRouter(prefix="/api/tasks", tags=["tasks"])


def _get_user_settings(user_id: int, db: Session) -> UserSettings | None:
    return db.query(UserSettings).filter(UserSettings.user_id == user_id).first()


@router.get("", response_model=List[TaskOut])
def list_tasks(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists all tasks belonging to the authenticated user."""
    db.query(Task).filter(Task.user_id == None).update({"user_id": current_user.id})  # noqa: E711
    db.commit()

    tasks = db.query(Task).filter(Task.user_id == current_user.id).order_by(Task.id.desc()).all()
    return [TaskOut.model_validate(t).model_dump(mode="json") for t in tasks]


@router.post("", status_code=status.HTTP_201_CREATED)
def create_task(
    body: TaskIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Creates a new task (stored in UTC) for the authenticated user and schedules reminders."""
    user_settings = _get_user_settings(current_user.id, db)
    tz_name = user_settings.timezone if user_settings and user_settings.timezone else DEFAULT_TIMEZONE

    raw_data = body.model_dump()
    raw_data["deadline"] = to_utc_naive(raw_data.get("deadline"), tz_name)
    raw_data["start_time"] = to_utc_naive(raw_data.get("start_time"), tz_name)

    data, warnings = task_agent.normalize(raw_data)
    reminder_mins = data.pop("reminder_minutes", None)
    if reminder_mins is None:
        reminder_mins = user_settings.reminder_minutes if user_settings else 10

    task = Task(
        user_id=current_user.id,
        reminder_minutes=reminder_mins,
        **data,
    )
    db.add(task)
    db.commit()
    db.refresh(task)

    user_pending = db.query(Task).filter(
        Task.user_id == current_user.id,
        Task.status == "pending",
    ).all()
    for c in conflict_agent.find(user_pending):
        if task.id in (c["task_a"], c["task_b"]):
            warnings.append("Conflict detected: " + c["message"])

    notification_service.sync_task_reminder(task, db, user_settings)

    return {
        "task": TaskOut.model_validate(task).model_dump(mode="json"),
        "warnings": warnings,
    }


@router.put("/{task_id}")
def update_task(
    task_id: int,
    body: TaskUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Updates an existing task (normalizing timestamps to UTC) and recalculates reminders."""
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == current_user.id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found or access denied")

    user_settings = _get_user_settings(current_user.id, db)
    tz_name = user_settings.timezone if user_settings and user_settings.timezone else DEFAULT_TIMEZONE

    update_data = body.model_dump(exclude_unset=True)
    if "deadline" in update_data:
        update_data["deadline"] = to_utc_naive(update_data["deadline"], tz_name)
    if "start_time" in update_data:
        update_data["start_time"] = to_utc_naive(update_data["start_time"], tz_name)

    for field, val in update_data.items():
        setattr(task, field, val)

    if body.status == "done" and not task.completed_at:
        task.completed_at = utc_now()
    elif body.status == "pending":
        task.completed_at = None

    db.commit()
    db.refresh(task)

    warnings = []
    user_pending = db.query(Task).filter(
        Task.user_id == current_user.id,
        Task.status == "pending",
    ).all()
    for c in conflict_agent.find(user_pending):
        if task.id in (c["task_a"], c["task_b"]):
            warnings.append("Conflict: " + c["message"])

    notification_service.sync_task_reminder(task, db, user_settings)

    return {
        "task": TaskOut.model_validate(task).model_dump(mode="json"),
        "warnings": warnings,
    }


@router.patch("/{task_id}/complete")
def complete(
    task_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Marks task as done and cancels upcoming reminders."""
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == current_user.id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found or access denied")

    task.status = "done"
    task.completed_at = utc_now()
    db.commit()

    notification_service.sync_task_reminder(task, db)

    return {"ok": True, "task": TaskOut.model_validate(task).model_dump(mode="json")}


@router.delete("/{task_id}")
def delete(
    task_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deletes a task and cancels all associated reminders."""
    task = db.query(Task).filter(Task.id == task_id, Task.user_id == current_user.id).first()
    if not task:
        raise HTTPException(status_code=404, detail="Task not found or access denied")

    notification_service.cancel_task_reminders(task.id, db)

    db.delete(task)
    db.commit()
    return {"ok": True}
