from sqlalchemy import Column, Integer, String, DateTime, Boolean, Float, ForeignKey, Text
from sqlalchemy.orm import relationship
from .database import Base
from .timezone_utils import utc_now


class User(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    full_name = Column(String(120), nullable=False)
    email = Column(String(255), unique=True, index=True, nullable=False)
    password_hash = Column(String(255), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=utc_now)

    # Relationships
    tasks = relationship("Task", back_populates="user", cascade="all, delete-orphan")
    notifications = relationship("Notification", back_populates="user", cascade="all, delete-orphan")
    settings = relationship("UserSettings", back_populates="user", uselist=False, cascade="all, delete-orphan")
    push_subscriptions = relationship("PushSubscription", back_populates="user", cascade="all, delete-orphan")


class UserSettings(Base):
    __tablename__ = "user_settings"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), unique=True, nullable=False)
    sound_enabled = Column(Boolean, default=True)
    sound_volume = Column(Float, default=0.8)
    notification_enabled = Column(Boolean, default=True)
    reminder_minutes = Column(Integer, default=10)
    work_start_hour = Column(Integer, default=8)
    work_end_hour = Column(Integer, default=20)
    timezone = Column(String(64), default="Asia/Kolkata")
    theme = Column(String(32), default="light")

    user = relationship("User", back_populates="settings")


class Task(Base):
    __tablename__ = "tasks"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=True, index=True)
    title = Column(String(255), nullable=False)
    description = Column(Text, default="")
    priority = Column(String(16), default="medium")        # high | medium | low
    deadline = Column(DateTime, nullable=True)             # stored in UTC
    duration_minutes = Column(Integer, default=60)
    start_time = Column(DateTime, nullable=True)           # fixed slot (stored in UTC)
    status = Column(String(16), default="pending")         # pending | done
    reminder_minutes = Column(Integer, default=10)         # minutes before start/deadline to alert
    completed_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now)

    user = relationship("User", back_populates="tasks")
    notifications = relationship("Notification", back_populates="task", cascade="all, delete-orphan")


class Notification(Base):
    __tablename__ = "notifications"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    task_id = Column(Integer, ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True, index=True)
    title = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    notification_type = Column(String(32), default="reminder")   # reminder | deadline | overdue | upcoming | conflict | system
    scheduled_notification_time = Column(DateTime, nullable=False, index=True)  # stored in UTC
    status = Column(String(32), default="pending")               # pending | delivered | read | dismissed | cancelled
    dedup_key = Column(String(255), unique=True, nullable=True, index=True)
    push_status = Column(String(32), default="pending", index=True)  # pending | processing | sent | retry_pending | failed | skipped | cancelled
    retry_count = Column(Integer, default=0)
    max_retries = Column(Integer, default=3)
    next_retry_at = Column(DateTime, nullable=True, index=True)
    push_sent_at = Column(DateTime, nullable=True)
    last_error = Column(Text, nullable=True)
    delivered_at = Column(DateTime, nullable=True)
    read_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now)

    user = relationship("User", back_populates="notifications")
    task = relationship("Task", back_populates="notifications")


class PushSubscription(Base):
    __tablename__ = "push_subscriptions"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True)
    endpoint = Column(Text, nullable=False)
    endpoint_hash = Column(String(64), unique=True, nullable=False, index=True)
    p256dh = Column(Text, nullable=False)
    auth = Column(Text, nullable=False)
    user_agent = Column(String(512), default="")
    device_label = Column(String(120), default="Browser Device")
    platform = Column(String(64), default="unknown")
    is_active = Column(Boolean, default=True, index=True)
    failure_count = Column(Integer, default=0)
    last_used_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    user = relationship("User", back_populates="push_subscriptions")


class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"

    id = Column(Integer, primary_key=True, index=True)
    user_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    token = Column(String(255), unique=True, index=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    used = Column(Boolean, default=False)
    created_at = Column(DateTime, default=utc_now)
