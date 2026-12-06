import os
from pathlib import Path
from typing import List
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
BACKEND_DIR = Path(__file__).resolve().parents[1]

# Load .env from project root or backend directory if present (never committed to git)
for env_candidate in (BASE_DIR / ".env", BACKEND_DIR / ".env"):
    if env_candidate.exists():
        load_dotenv(env_candidate, override=False)


def _normalize_database_url(raw_url: str) -> str:
    """Normalizes Render's postgres:// URL to SQLAlchemy's postgresql:// format."""
    if raw_url.startswith("postgres://"):
        return raw_url.replace("postgres://", "postgresql://", 1)
    return raw_url


ENVIRONMENT: str = os.environ.get("ENVIRONMENT", "development").strip().lower()
IS_PRODUCTION: bool = ENVIRONMENT == "production"

DEFAULT_SQLITE_URL = f"sqlite:///{(BACKEND_DIR / 'smartday.db').as_posix()}"
DATABASE_URL: str = _normalize_database_url(os.environ.get("DATABASE_URL", DEFAULT_SQLITE_URL).strip())

SECRET_KEY: str = os.environ.get(
    "SECRET_KEY",
    "smartday_dev_only_secret_key_change_in_production_2026"
)

APP_BASE_URL: str = os.environ.get("APP_BASE_URL", "http://127.0.0.1:8000").strip().rstrip("/")

_raw_origins = os.environ.get("ALLOWED_ORIGINS", "").strip()
if _raw_origins:
    ALLOWED_ORIGINS: List[str] = [o.strip().rstrip("/") for o in _raw_origins.split(",") if o.strip()]
elif IS_PRODUCTION:
    ALLOWED_ORIGINS = [APP_BASE_URL] if APP_BASE_URL else []
else:
    ALLOWED_ORIGINS = ["*"]

# VAPID Web Push Keys
VAPID_PUBLIC_KEY: str = os.environ.get("VAPID_PUBLIC_KEY", "").strip()
VAPID_PRIVATE_KEY: str = os.environ.get("VAPID_PRIVATE_KEY", "").strip().replace("\\n", "\n")

_raw_claims = os.environ.get("VAPID_CLAIMS_EMAIL", "mailto:admin@smartday.ai").strip()
if _raw_claims and not _raw_claims.startswith("mailto:"):
    VAPID_CLAIMS_EMAIL: str = f"mailto:{_raw_claims}"
else:
    VAPID_CLAIMS_EMAIL = _raw_claims or "mailto:admin@smartday.ai"

# Cookie Security
COOKIE_SECURE: bool = IS_PRODUCTION or APP_BASE_URL.startswith("https://")

# Timezone & Worker Settings
DEFAULT_TIMEZONE: str = os.environ.get("DEFAULT_TIMEZONE", "Asia/Kolkata").strip() or "Asia/Kolkata"
WORKER_POLL_INTERVAL_SECONDS: int = max(2, int(os.environ.get("WORKER_POLL_INTERVAL_SECONDS", "10")))
MAX_PUSH_RETRIES: int = max(1, int(os.environ.get("MAX_PUSH_RETRIES", "3")))
