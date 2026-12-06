from typing import List
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..database import get_db
from ..models import User, UserSettings, Notification
from ..schemas import NotificationOut, NotificationPollResponse
from ..auth import get_current_user
from ..services import notification_service
from ..timezone_utils import utc_now, utc_to_iso_z

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


@router.get("", response_model=List[NotificationOut])
def get_notifications(
    filter: str = Query("all", pattern="^(all|unread|upcoming|history|alerts)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists notifications for the authenticated user based on filter."""
    return notification_service.list_user_notifications(current_user.id, filter, db)


@router.get("/unread-count")
def get_unread_count(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns count of delivered (unread) notifications for the badge."""
    count = db.query(Notification).filter(
        Notification.user_id == current_user.id,
        Notification.status == "delivered",
    ).count()
    return {"unread_count": count}


@router.get("/poll", response_model=NotificationPollResponse)
def poll_notifications(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Polls for due in-app reminders (scheduled_notification_time <= utc_now).
    Atomically marks them delivered to prevent duplicate sounds/popups.
    """
    settings = db.query(UserSettings).filter(UserSettings.user_id == current_user.id).first()
    sound_enabled = settings.sound_enabled if settings else True
    sound_volume = settings.sound_volume if settings else 0.8
    notif_enabled = settings.notification_enabled if settings else True

    now = utc_now()
    if not notif_enabled:
        return {
            "notifications": [],
            "sound_enabled": False,
            "sound_volume": sound_volume,
            "current_time": utc_to_iso_z(now),
        }

    due_items = notification_service.poll_due_notifications(current_user.id, db, now)
    return {
        "notifications": [NotificationOut.model_validate(n).model_dump(mode="json") for n in due_items],
        "sound_enabled": sound_enabled,
        "sound_volume": sound_volume,
        "current_time": utc_to_iso_z(now),
    }


@router.patch("/{notification_id}/read")
def mark_notification_read(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    success = notification_service.mark_read(notification_id, current_user.id, db)
    if not success:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"ok": True}


@router.post("/mark-all-read")
def mark_all_notifications_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    count = notification_service.mark_all_read(current_user.id, db)
    return {"ok": True, "marked_count": count}


@router.patch("/{notification_id}/dismiss")
def dismiss_notification(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    success = notification_service.dismiss_notification(notification_id, current_user.id, db)
    if not success:
        raise HTTPException(status_code=404, detail="Notification not found")
    return {"ok": True}


@router.delete("/clear")
def clear_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    deleted = notification_service.clear_notification_history(current_user.id, db)
    return {"ok": True, "deleted_count": deleted}
