from sqlalchemy import create_engine, inspect, text
from sqlalchemy.orm import sessionmaker, declarative_base

from .config import DATABASE_URL

IS_SQLITE = DATABASE_URL.startswith("sqlite")

if IS_SQLITE:
    engine = create_engine(DATABASE_URL, connect_args={"check_same_thread": False})
else:
    engine = create_engine(DATABASE_URL, pool_pre_ping=True, pool_recycle=300)

SessionLocal = sessionmaker(bind=engine, autoflush=False)
Base = declarative_base()


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _add_column_if_missing(conn, inspector, table_name: str, column_name: str, ddl_type: str):
    """Safely adds a column to an existing table on both SQLite and PostgreSQL."""
    if not inspector.has_table(table_name):
        return
    existing_cols = {c["name"] for c in inspector.get_columns(table_name)}
    if column_name not in existing_cols:
        conn.execute(text(f"ALTER TABLE {table_name} ADD COLUMN {column_name} {ddl_type}"))


def migrate_db():
    """Safely creates new tables and adds missing columns without losing existing data."""
    # Ensure all models are imported before create_all
    from . import models  # noqa: F401

    Base.metadata.create_all(bind=engine)
    inspector = inspect(engine)
    bool_true = "1" if IS_SQLITE else "TRUE"

    with engine.connect() as conn:
        _add_column_if_missing(conn, inspector, "users", "is_active", f"BOOLEAN DEFAULT {bool_true}")

        _add_column_if_missing(conn, inspector, "tasks", "user_id", "INTEGER REFERENCES users(id)")
        _add_column_if_missing(conn, inspector, "tasks", "reminder_minutes", "INTEGER DEFAULT 10")
        _add_column_if_missing(conn, inspector, "tasks", "completed_at", "TIMESTAMP")

        _add_column_if_missing(conn, inspector, "notifications", "dedup_key", "VARCHAR(255)")
        _add_column_if_missing(conn, inspector, "notifications", "push_status", "VARCHAR(32) DEFAULT 'pending'")
        _add_column_if_missing(conn, inspector, "notifications", "retry_count", "INTEGER DEFAULT 0")
        _add_column_if_missing(conn, inspector, "notifications", "max_retries", "INTEGER DEFAULT 3")
        _add_column_if_missing(conn, inspector, "notifications", "next_retry_at", "TIMESTAMP")
        _add_column_if_missing(conn, inspector, "notifications", "push_sent_at", "TIMESTAMP")
        _add_column_if_missing(conn, inspector, "notifications", "last_error", "TEXT")
        conn.commit()
