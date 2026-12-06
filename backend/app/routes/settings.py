from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..config import DEFAULT_TIMEZONE
from ..database import get_db
from ..models import User, UserSettings
from ..schemas import SettingsIn, SettingsOut
from ..auth import get_current_user

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("", response_model=SettingsOut)
def get_settings(current_user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    settings = db.query(UserSettings).filter(UserSettings.user_id == current_user.id).first()
    if not settings:
        settings = UserSettings(user_id=current_user.id, timezone=DEFAULT_TIMEZONE)
        db.add(settings)
        db.commit()
        db.refresh(settings)
    return settings


@router.put("", response_model=SettingsOut)
def update_settings(
    body: SettingsIn,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    settings = db.query(UserSettings).filter(UserSettings.user_id == current_user.id).first()
    if not settings:
        settings = UserSettings(user_id=current_user.id)
        db.add(settings)

    settings.sound_enabled = body.sound_enabled
    settings.sound_volume = body.sound_volume
    settings.notification_enabled = body.notification_enabled
    settings.reminder_minutes = body.reminder_minutes
    settings.work_start_hour = body.work_start_hour
    settings.work_end_hour = body.work_end_hour
    settings.timezone = body.timezone or DEFAULT_TIMEZONE
    settings.theme = body.theme

    db.commit()
    db.refresh(settings)
    return settings
