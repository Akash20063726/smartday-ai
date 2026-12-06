from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..config import DEFAULT_TIMEZONE
from ..database import get_db
from ..models import Task, User, UserSettings, Notification
from ..agents import coordinator_agent
from ..auth import get_current_user
from ..timezone_utils import utc_now, local_naive_to_aware_iso

router = APIRouter(prefix="/api", tags=["dashboard"])


@router.get("/dashboard")
def dashboard(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    now_utc = utc_now()

    settings = db.query(UserSettings).filter(UserSettings.user_id == current_user.id).first()
    start_hour = settings.work_start_hour if settings else 8
    end_hour = settings.work_end_hour if settings else 20
    tz_name = settings.timezone if settings and settings.timezone else DEFAULT_TIMEZONE

    all_user_tasks = db.query(Task).filter(Task.user_id == current_user.id).all()
    pending = [t for t in all_user_tasks if t.status == "pending"]
    completed = [t for t in all_user_tasks if t.status == "done"]

    coordinated = coordinator_agent.coordinate(
        pending,
        now_utc,
        tz_name=tz_name,
        day_start=start_hour,
        day_end=end_hour,
    )
    ranked = coordinated["ranked"]
    plan = coordinated["schedule"]
    conflicts = coordinated["conflicts"]
    rule_reminders = coordinated["reminders"]

    overdue_count = sum(1 for r in ranked if r["status"] == "overdue")
    due_today_count = sum(1 for r in ranked if r["status"] == "due_today")
    total_count = len(all_user_tasks)
    completed_count = len(completed)
    completion_rate = round((completed_count / total_count * 100), 1) if total_count > 0 else 0.0

    unread_notifs = db.query(Notification).filter(
        Notification.user_id == current_user.id,
        Notification.status == "delivered",
    ).count()

    return {
        "now": coordinated["now"],
        "timezone": tz_name,
        "stats": {
            "total_tasks": total_count,
            "pending_tasks": len(pending),
            "completed_tasks": completed_count,
            "overdue_tasks": overdue_count,
            "due_today_tasks": due_today_count,
            "completion_rate": completion_rate,
            "conflicts_count": len(conflicts),
            "unread_notifications": unread_notifs,
        },
        "ranked": [{
            "id": r["task"].id,
            "title": r["task"].title,
            "description": r["task"].description or "",
            "priority": r["task"].priority,
            "deadline": local_naive_to_aware_iso(r["task"].deadline, tz_name) if r["task"].deadline else None,
            "duration_minutes": r["task"].duration_minutes,
            "start_time": local_naive_to_aware_iso(r["task"].start_time, tz_name) if r["task"].start_time else None,
            "reminder_minutes": r["task"].reminder_minutes,
            "rank": r["rank"],
            "score": r["score"],
            "status": r["status"],
            "hours_left": r["hours_left"],
            "reason": r["reason"],
        } for r in ranked],
        "schedule": plan,
        "conflicts": conflicts,
        "reminders": rule_reminders,
    }
