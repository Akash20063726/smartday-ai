import logging
from datetime import datetime, timedelta
from typing import Dict, Optional
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session

from ..config import MAX_PUSH_RETRIES
from ..models import Notification, Task, User, UserSettings
from ..services import push_service
from ..timezone_utils import utc_now

logger = logging.getLogger("smartday.worker")


def process_due_reminders(db: Session, now: Optional[datetime] = None, batch_size: int = 100) -> Dict[str, int]:
    """
    Processes all due pending/retryable/stale reminders in the database.
    Uses atomic status claiming to avoid duplicate delivery across multiple workers.
    Recovers overdue pending reminders automatically after restarts.
    """
    if now is None:
        now = utc_now()

    stats = {
        "scanned": 0,
        "claimed": 0,
        "sent": 0,
        "retried": 0,
        "failed": 0,
        "skipped": 0,
        "cancelled": 0,
    }

    candidates = db.query(Notification.id).filter(
        or_(
            and_(
                Notification.push_status == "pending",
                Notification.scheduled_notification_time <= now,
            ),
            and_(
                Notification.push_status == "retry_pending",
                or_(Notification.next_retry_at == None, Notification.next_retry_at <= now),  # noqa: E711
            ),
            and_(
                Notification.push_status == "processing",
                Notification.next_retry_at != None,  # noqa: E711
                Notification.next_retry_at <= now,
            ),
        )
    ).order_by(Notification.scheduled_notification_time.asc()).limit(batch_size).all()

    candidate_ids = [row[0] for row in candidates]
    stats["scanned"] = len(candidate_ids)

    for notif_id in candidate_ids:
        # Atomic claim so two concurrent workers cannot process the same reminder
        lease_until = now + timedelta(minutes=2)
        claimed_count = db.query(Notification).filter(
            Notification.id == notif_id,
            or_(
                and_(
                    Notification.push_status == "pending",
                    Notification.scheduled_notification_time <= now,
                ),
                and_(
                    Notification.push_status == "retry_pending",
                    or_(Notification.next_retry_at == None, Notification.next_retry_at <= now),  # noqa: E711
                ),
                and_(
                    Notification.push_status == "processing",
                    Notification.next_retry_at != None,  # noqa: E711
                    Notification.next_retry_at <= now,
                ),
            ),
        ).update(
            {
                "push_status": "processing",
                "next_retry_at": lease_until,
            },
            synchronize_session=False,
        )
        db.commit()

        if claimed_count != 1:
            continue

        stats["claimed"] += 1
        notif = db.get(Notification, notif_id)
        if not notif:
            continue

        # Check cancelled/dismissed status
        if notif.status in ("cancelled", "dismissed"):
            notif.push_status = "cancelled"
            notif.next_retry_at = None
            db.commit()
            stats["cancelled"] += 1
            continue

        # Check associated task status
        if notif.task_id:
            task = db.get(Task, notif.task_id)
            if not task or task.status == "done":
                notif.status = "cancelled"
                notif.push_status = "cancelled"
                notif.next_retry_at = None
                db.commit()
                stats["cancelled"] += 1
                logger.info("Cancelled reminder %s because task %s is done or deleted.", notif.id, notif.task_id)
                continue

        # Check user active status and notification preferences
        user = db.get(User, notif.user_id)
        if not user or not user.is_active:
            notif.push_status = "skipped"
            notif.next_retry_at = None
            notif.last_error = "User missing or disabled"
            db.commit()
            stats["skipped"] += 1
            continue

        settings = db.query(UserSettings).filter(UserSettings.user_id == user.id).first()
        if settings and not settings.notification_enabled:
            notif.push_status = "skipped"
            notif.next_retry_at = None
            notif.last_error = "Notifications disabled in user settings"
            db.commit()
            stats["skipped"] += 1
            logger.info("Skipped reminder %s for user %s (notifications disabled).", notif.id, user.id)
            continue

        # Build Web Push notification payload
        payload = {
            "title": notif.title,
            "body": notif.message,
            "tag": notif.dedup_key or f"smartday-notif-{notif.id}",
            "notification_id": notif.id,
            "task_id": notif.task_id,
            "notification_type": notif.notification_type,
            "url": "/dashboard.html",
        }

        result = push_service.send_push_to_user(user.id, payload, db)

        if result["sent"] > 0:
            notif.push_status = "sent"
            notif.push_sent_at = now
            notif.next_retry_at = None
            notif.last_error = None
            if notif.status == "pending":
                notif.status = "delivered"
                notif.delivered_at = now
            db.commit()
            stats["sent"] += 1
            logger.info(
                "Sent Web Push for reminder %s (user=%s, sent=%s, expired_removed=%s).",
                notif.id, user.id, result["sent"], result["expired_removed"],
            )
        elif result["total"] == 0 or result["expired_removed"] == result["total"]:
            notif.push_status = "skipped"
            notif.next_retry_at = None
            notif.last_error = (
                "; ".join(result["errors"]) if result["errors"] else "No active device subscriptions"
            )
            db.commit()
            stats["skipped"] += 1
        elif result["retryable"]:
            notif.retry_count = (notif.retry_count or 0) + 1
            max_r = notif.max_retries or MAX_PUSH_RETRIES
            if notif.retry_count >= max_r:
                notif.push_status = "failed"
                notif.next_retry_at = None
                notif.last_error = "; ".join(result["errors"])
                db.commit()
                stats["failed"] += 1
                logger.error(
                    "Reminder %s failed permanently after %s retries: %s",
                    notif.id, notif.retry_count, notif.last_error,
                )
            else:
                backoff_sec = 30 * (2 ** (notif.retry_count - 1))
                notif.push_status = "retry_pending"
                notif.next_retry_at = now + timedelta(seconds=backoff_sec)
                notif.last_error = "; ".join(result["errors"])
                db.commit()
                stats["retried"] += 1
                logger.warning(
                    "Reminder %s scheduled for retry %s/%s in %ss: %s",
                    notif.id, notif.retry_count, max_r, backoff_sec, notif.last_error,
                )
        else:
            notif.push_status = "failed"
            notif.next_retry_at = None
            notif.last_error = "; ".join(result["errors"])
            db.commit()
            stats["failed"] += 1
            logger.error("Reminder %s failed (non-retryable): %s", notif.id, notif.last_error)

    return stats
