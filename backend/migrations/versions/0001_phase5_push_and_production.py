"""Initial schema and push notification tables

Revision ID: 0001_phase5
Revises:
Create Date: 2026-12-06
"""
from typing import Sequence, Union
from alembic import op
import sqlalchemy as sa
from sqlalchemy import inspect

revision: str = "0001_phase5"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_table(conn, name: str) -> bool:
    return inspect(conn).has_table(name)


def _has_col(conn, table: str, col: str) -> bool:
    return col in {c["name"] for c in inspect(conn).get_columns(table)}


def upgrade() -> None:
    conn = op.get_bind()

    if not _has_table(conn, "users"):
        op.create_table(
            "users",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("full_name", sa.String(120), nullable=False),
            sa.Column("email", sa.String(255), nullable=False, unique=True),
            sa.Column("password_hash", sa.String(255), nullable=False),
            sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
        op.create_index("ix_users_email", "users", ["email"], unique=True)
    elif not _has_col(conn, "users", "is_active"):
        op.add_column("users", sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")))

    if not _has_table(conn, "user_settings"):
        op.create_table(
            "user_settings",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("sound_enabled", sa.Boolean(), server_default=sa.text("true")),
            sa.Column("sound_volume", sa.Float(), server_default="0.8"),
            sa.Column("notification_enabled", sa.Boolean(), server_default=sa.text("true")),
            sa.Column("reminder_minutes", sa.Integer(), server_default="10"),
            sa.Column("work_start_hour", sa.Integer(), server_default="8"),
            sa.Column("work_end_hour", sa.Integer(), server_default="20"),
            sa.Column("timezone", sa.String(64), server_default="Asia/Kolkata"),
            sa.Column("theme", sa.String(32), server_default="light"),
        )

    if not _has_table(conn, "tasks"):
        op.create_table(
            "tasks",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=True),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("description", sa.Text(), server_default=""),
            sa.Column("priority", sa.String(16), server_default="medium"),
            sa.Column("deadline", sa.DateTime(), nullable=True),
            sa.Column("duration_minutes", sa.Integer(), server_default="60"),
            sa.Column("start_time", sa.DateTime(), nullable=True),
            sa.Column("status", sa.String(16), server_default="pending"),
            sa.Column("reminder_minutes", sa.Integer(), server_default="10"),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
    else:
        if not _has_col(conn, "tasks", "user_id"):
            op.add_column("tasks", sa.Column("user_id", sa.Integer(), nullable=True))
        if not _has_col(conn, "tasks", "reminder_minutes"):
            op.add_column("tasks", sa.Column("reminder_minutes", sa.Integer(), server_default="10"))
        if not _has_col(conn, "tasks", "completed_at"):
            op.add_column("tasks", sa.Column("completed_at", sa.DateTime(), nullable=True))

    if not _has_table(conn, "notifications"):
        op.create_table(
            "notifications",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("task_id", sa.Integer(), sa.ForeignKey("tasks.id", ondelete="CASCADE"), nullable=True),
            sa.Column("title", sa.String(255), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("notification_type", sa.String(32), server_default="reminder"),
            sa.Column("scheduled_notification_time", sa.DateTime(), nullable=False),
            sa.Column("status", sa.String(32), server_default="pending"),
            sa.Column("dedup_key", sa.String(255), unique=True, nullable=True),
            sa.Column("push_status", sa.String(32), server_default="pending"),
            sa.Column("retry_count", sa.Integer(), server_default="0"),
            sa.Column("max_retries", sa.Integer(), server_default="3"),
            sa.Column("next_retry_at", sa.DateTime(), nullable=True),
            sa.Column("push_sent_at", sa.DateTime(), nullable=True),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("delivered_at", sa.DateTime(), nullable=True),
            sa.Column("read_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )
    else:
        for col_name, col_obj in [
            ("dedup_key", sa.Column("dedup_key", sa.String(255), nullable=True)),
            ("push_status", sa.Column("push_status", sa.String(32), server_default="pending")),
            ("retry_count", sa.Column("retry_count", sa.Integer(), server_default="0")),
            ("max_retries", sa.Column("max_retries", sa.Integer(), server_default="3")),
            ("next_retry_at", sa.Column("next_retry_at", sa.DateTime(), nullable=True)),
            ("push_sent_at", sa.Column("push_sent_at", sa.DateTime(), nullable=True)),
            ("last_error", sa.Column("last_error", sa.Text(), nullable=True)),
        ]:
            if not _has_col(conn, "notifications", col_name):
                op.add_column("notifications", col_obj)

    if not _has_table(conn, "push_subscriptions"):
        op.create_table(
            "push_subscriptions",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("endpoint", sa.Text(), nullable=False),
            sa.Column("endpoint_hash", sa.String(64), nullable=False, unique=True),
            sa.Column("p256dh", sa.Text(), nullable=False),
            sa.Column("auth", sa.Text(), nullable=False),
            sa.Column("user_agent", sa.String(512), server_default=""),
            sa.Column("device_label", sa.String(120), server_default="Browser Device"),
            sa.Column("platform", sa.String(64), server_default="unknown"),
            sa.Column("is_active", sa.Boolean(), server_default=sa.text("true")),
            sa.Column("failure_count", sa.Integer(), server_default="0"),
            sa.Column("last_used_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=True),
            sa.Column("updated_at", sa.DateTime(), nullable=True),
        )

    if not _has_table(conn, "password_reset_tokens"):
        op.create_table(
            "password_reset_tokens",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("user_id", sa.Integer(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("token", sa.String(255), nullable=False, unique=True),
            sa.Column("expires_at", sa.DateTime(), nullable=False),
            sa.Column("used", sa.Boolean(), server_default=sa.text("false")),
            sa.Column("created_at", sa.DateTime(), nullable=True),
        )


def downgrade() -> None:
    op.drop_table("push_subscriptions")
