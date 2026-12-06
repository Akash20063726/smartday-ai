from datetime import datetime
from datetime import timedelta
from typing import Optional, List
from sqlalchemy.orm import Session

from ..config import DEFAULT_TIMEZONE, MAX_PUSH_RETRIES
from ..models import Task, Notification, UserSettings
from ..timezone_utils import format_in_timezone, utc_now


def _upsert_task_reminder(
    task: Task,
    kind: str,  # "start" | "deadline"
    target_time_utc: datetime,
    lead_time: int,
    tz_name: str,
    db: Session,
):
    """Creates or updates a deduplicated reminder row for a task's start_time or deadline."""
    dedup_key = f"task:{task.id}:{kind}"
    scheduled_alert_utc = target_time_utc - timedelta(minutes=lead_time)
    formatted_target = format_in_timezone(target_time_utc, tz_name)

    if kind == "start":
        notif_type = "reminder"
        title = f"Reminder: {task.title}"
        msg = f"'{task.title}' starts at {formatted_target} (in {lead_time} min)."
    else:
        notif_type = "deadline"
        title = f"Deadline Alert: {task.title}"
        msg = f"'{task.title}' is due at {formatted_target} (in {lead_time} min)."

    existing = db.query(Notification).filter(
        Notification.dedup_key == dedup_key
    ).first()

    # Fallback check for legacy notifications created without dedup_key
    if not existing and kind == "start":
        existing = db.query(Notification).filter(
            Notification.task_id == task.id,
            Notification.notification_type == "reminder",
        ).order_by(Notification.id.asc()).first()
        if existing and not existing.dedup_key:
            existing.dedup_key = dedup_key

    now = utc_now()
    if existing:
        if existing.status in ("pending", "cancelled") or scheduled_alert_utc > now:
            existing.title = title
            existing.message = msg
            existing.notification_type = notif_type
            existing.scheduled_notification_time = scheduled_alert_utc
            existing.status = "pending"
            existing.push_status = "pending"
            existing.retry_count = 0
            existing.next_retry_at = None
            existing.last_error = None
            existing.push_sent_at = None
            existing.delivered_at = None
            existing.read_at = None
    else:
        new_notif = Notification(
            user_id=task.user_id,
            task_id=task.id,
            title=title,
            message=msg,
            notification_type=notif_type,
            scheduled_notification_time=scheduled_alert_utc,
            status="pending",
            dedup_key=dedup_key,
            push_status="pending",
            retry_count=0,
            max_retries=MAX_PUSH_RETRIES,
        )
        db.add(new_notif)


def _cancel_task_reminder_kind(task_id: int, kind: str, db: Session):
    dedup_key = f"task:{task_id}:{kind}"
    db.query(Notification).filter(
        Notification.task_id == task_id,
        Notification.dedup_key == dedup_key,
        Notification.status == "pending",
    ).update({"status": "cancelled", "push_status": "cancelled"})


def sync_task_reminder(task: Task, db: Session, user_settings: Optional[UserSettings] = None):
    """
    Creates, updates, or cancels reminders for a task based on its start_time and deadline.
    All stored notification timestamps are in UTC; message times display in user's timezone (default Asia/Kolkata).
    """
    if not task.user_id:
        return

    # If task is completed, cancel all future pending reminders
    if task.status == "done":
        db.query(Notification).filter(
            Notification.task_id == task.id,
            Notification.status == "pending",
        ).update({"status": "cancelled", "push_status": "cancelled"})
        db.query(Notification).filter(
            Notification.task_id == task.id,
            Notification.push_status.in_(["pending", "retry_pending"]),
        ).update({"push_status": "cancelled"})
        db.commit()
        return

    tz_name = (user_settings.timezone if user_settings and user_settings.timezone else DEFAULT_TIMEZONE)

    # Determine lead time
    if task.reminder_minutes is not None and task.reminder_minutes > 0:
        lead_time = task.reminder_minutes
    elif user_settings and user_settings.reminder_minutes > 0:
        lead_time = user_settings.reminder_minutes
    else:
        lead_time = 10

    if task.start_time:
        _upsert_task_reminder(task, "start", task.start_time, lead_time, tz_name, db)
    else:
        _cancel_task_reminder_kind(task.id, "start", db)
        # Also cancel legacy start reminders without dedup_key
        db.query(Notification).filter(
            Notification.task_id == task.id,
            Notification.notification_type == "reminder",
            Notification.status == "pending",
        ).update({"status": "cancelled", "push_status": "cancelled"})

    # Generate deadline reminder if deadline is set and distinct from start_time
    if task.deadline and task.deadline != task.start_time:
        _upsert_task_reminder(task, "deadline", task.deadline, lead_time, tz_name, db)
    else:
        _cancel_task_reminder_kind(task.id, "deadline", db)

    db.commit()


def cancel_task_reminders(task_id: int, db: Session):
    """Cancels all pending reminders for a task (e.g. before deletion or completion)."""
    db.query(Notification).filter(
        Notification.task_id == task_id,
        Notification.status == "pending",
    ).update({"status": "cancelled", "push_status": "cancelled"})
    db.query(Notification).filter(
        Notification.task_id == task_id,
        Notification.push_status.in_(["pending", "retry_pending"]),
    ).update({"push_status": "cancelled"})
    db.commit()


def poll_due_notifications(user_id: int, db: Session, now: Optional[datetime] = None) -> List[Notification]:
    """
    Atomically retrieves and marks as 'delivered' all pending notifications whose
    scheduled_notification_time <= now (UTC). Prevents duplicate in-app triggers.
    """
    if now is None:
        now = utc_now()

    due_items = db.query(Notification).filter(
        Notification.user_id == user_id,
        Notification.status == "pending",
        Notification.scheduled_notification_time <= now,
    ).all()

    delivered_items = []
    for item in due_items:
        if item.task and item.task.status == "done":
            item.status = "cancelled"
            item.push_status = "cancelled"
            continue
        item.status = "delivered"
        item.delivered_at = now
        delivered_items.append(item)

    if due_items:
        db.commit()

    return delivered_items


def mark_read(notification_id: int, user_id: int, db: Session) -> bool:
    notif = db.query(Notification).filter(
        Notification.id == notification_id,
        Notification.user_id == user_id,
    ).first()
    if notif:
        notif.status = "read"
        notif.read_at = utc_now()
        db.commit()
        return True
    return False


def mark_all_read(user_id: int, db: Session) -> int:
    now = utc_now()
    count = db.query(Notification).filter(
        Notification.user_id == user_id,
        Notification.status == "delivered",
    ).update({"status": "read", "read_at": now})
    db.commit()
    return count


def dismiss_notification(notification_id: int, user_id: int, db: Session) -> bool:
    notif = db.query(Notification).filter(
        Notification.id == notification_id,
        Notification.user_id == user_id,
    ).first()
    if notif:
        notif.status = "dismissed"
        if notif.push_status in ("pending", "retry_pending"):
            notif.push_status = "cancelled"
        db.commit()
        return True
    return False


def clear_notification_history(user_id: int, db: Session) -> int:
    deleted = db.query(Notification).filter(
        Notification.user_id == user_id,
        Notification.status.in_(["delivered", "read", "dismissed", "cancelled"]),
    ).delete(synchronize_session=False)
    db.commit()
    return deleted


def list_user_notifications(user_id: int, filter_mode: str, db: Session) -> List[Notification]:
    q = db.query(Notification).filter(Notification.user_id == user_id)
    if filter_mode == "unread":
        q = q.filter(Notification.status == "delivered")
    elif filter_mode == "upcoming":
        q = q.filter(Notification.status == "pending")
    elif filter_mode == "history":
        q = q.filter(Notification.status.in_(["delivered", "read", "dismissed"]))
    elif filter_mode == "alerts":
        q = q.filter(Notification.notification_type.in_(["overdue", "conflict", "reminder", "deadline"]))

    return q.order_by(Notification.scheduled_notification_time.desc(), Notification.id.desc()).all()
