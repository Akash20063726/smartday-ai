from datetime import datetime, timezone
from typing import Annotated, Literal, Optional, List
from pydantic import BaseModel, Field, EmailStr, PlainSerializer


def _serialize_utc(dt: Optional[datetime]) -> Optional[str]:
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return dt.isoformat() + "Z"


UTCDateTime = Annotated[datetime, PlainSerializer(_serialize_utc, return_type=str)]


# ==================== User & Auth Schemas ====================

class UserRegister(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: EmailStr
    password: str = Field(min_length=6, max_length=128)


class UserLogin(BaseModel):
    email: EmailStr
    password: str
    remember_me: bool = False


class UserOut(BaseModel):
    id: int
    full_name: str
    email: str
    is_active: bool = True
    created_at: UTCDateTime
    model_config = {"from_attributes": True}


class UserProfileUpdate(BaseModel):
    full_name: str = Field(min_length=1, max_length=120)
    email: EmailStr


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=6, max_length=128)


class ForgotPasswordRequest(BaseModel):
    email: EmailStr


class ResetPasswordRequest(BaseModel):
    token: str
    new_password: str = Field(min_length=6, max_length=128)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ==================== Settings Schemas ====================

class SettingsIn(BaseModel):
    sound_enabled: bool = True
    sound_volume: float = Field(default=0.8, ge=0.0, le=1.0)
    notification_enabled: bool = True
    reminder_minutes: int = Field(default=10, ge=1, le=1440)
    work_start_hour: int = Field(default=8, ge=0, le=23)
    work_end_hour: int = Field(default=20, ge=1, le=24)
    timezone: str = "Asia/Kolkata"
    theme: str = "light"


class SettingsOut(SettingsIn):
    id: int
    user_id: int
    model_config = {"from_attributes": True}


# ==================== Task Schemas ====================

class TaskIn(BaseModel):
    title: str = Field(min_length=1, max_length=255)
    description: str = ""
    priority: Literal["high", "medium", "low"] = "medium"
    deadline: Optional[datetime] = None
    duration_minutes: int = Field(default=60, gt=0, le=720)
    start_time: Optional[datetime] = None
    reminder_minutes: Optional[int] = Field(default=10, ge=0, le=1440)


class TaskUpdate(BaseModel):
    title: Optional[str] = Field(default=None, min_length=1, max_length=255)
    description: Optional[str] = None
    priority: Optional[Literal["high", "medium", "low"]] = None
    deadline: Optional[datetime] = None
    duration_minutes: Optional[int] = Field(default=None, gt=0, le=720)
    start_time: Optional[datetime] = None
    status: Optional[Literal["pending", "done"]] = None
    reminder_minutes: Optional[int] = Field(default=None, ge=0, le=1440)


class TaskOut(BaseModel):
    id: int
    user_id: Optional[int] = None
    title: str
    description: str = ""
    priority: Literal["high", "medium", "low"] = "medium"
    deadline: Optional[UTCDateTime] = None
    duration_minutes: int = 60
    start_time: Optional[UTCDateTime] = None
    status: str
    reminder_minutes: int = 10
    completed_at: Optional[UTCDateTime] = None
    created_at: UTCDateTime
    model_config = {"from_attributes": True}


# ==================== Notification Schemas ====================

class NotificationOut(BaseModel):
    id: int
    user_id: int
    task_id: Optional[int] = None
    title: str
    message: str
    notification_type: str
    scheduled_notification_time: UTCDateTime
    status: str
    push_status: str = "pending"
    retry_count: int = 0
    push_sent_at: Optional[UTCDateTime] = None
    delivered_at: Optional[UTCDateTime] = None
    read_at: Optional[UTCDateTime] = None
    created_at: UTCDateTime
    model_config = {"from_attributes": True}


class NotificationPollResponse(BaseModel):
    notifications: List[NotificationOut]
    sound_enabled: bool
    sound_volume: float
    current_time: str


# ==================== Web Push Subscription Schemas ====================

class PushSubscriptionKeys(BaseModel):
    p256dh: str = Field(min_length=10)
    auth: str = Field(min_length=6)


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=10)
    keys: PushSubscriptionKeys
    expirationTime: Optional[int] = None
    device_label: Optional[str] = Field(default=None, max_length=120)
    platform: Optional[str] = Field(default=None, max_length=64)


class PushUnsubscribeIn(BaseModel):
    endpoint: Optional[str] = None


class PushSubscriptionOut(BaseModel):
    id: int
    device_label: str
    platform: str
    is_active: bool
    failure_count: int
    last_used_at: Optional[UTCDateTime] = None
    created_at: UTCDateTime
    model_config = {"from_attributes": True}


# ==================== AI Assistant Schemas ====================

class AIChatIn(BaseModel):
    message: str = Field(min_length=1)


class AIChatOut(BaseModel):
    reply: str
    suggested_actions: Optional[List[str]] = None
