from datetime import datetime, timedelta, timezone
from typing import Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from .config import DEFAULT_TIMEZONE

IST_FALLBACK = timezone(timedelta(hours=5, minutes=30))


def utc_now() -> datetime:
    """Returns current UTC time as a naive datetime for consistent SQLite/PostgreSQL storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def get_tz(tz_name: Optional[str] = None):
    """Resolves a timezone object, defaulting to Asia/Kolkata."""
    name = (tz_name or DEFAULT_TIMEZONE).strip() or "Asia/Kolkata"
    if name.upper() == "UTC":
        return timezone.utc
    try:
        return ZoneInfo(name)
    except ZoneInfoNotFoundError:
        if name == "Asia/Kolkata":
            return IST_FALLBACK
        return timezone.utc


def to_utc_naive(dt: Optional[datetime], source_tz: Optional[str] = None) -> Optional[datetime]:
    """
    Converts an incoming datetime to naive UTC for consistent DB storage.
    - Timezone-aware datetimes are converted from their own offset to UTC.
    - Naive datetimes are interpreted in source_tz (default Asia/Kolkata) and converted to UTC.
    """
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    tz = get_tz(source_tz)
    aware_local = dt.replace(tzinfo=tz)
    return aware_local.astimezone(timezone.utc).replace(tzinfo=None)


def utc_to_local_naive(dt_utc: Optional[datetime], target_tz: Optional[str] = None) -> Optional[datetime]:
    """Converts stored naive UTC datetime into target timezone naive datetime."""
    if dt_utc is None:
        return None
    if dt_utc.tzinfo is not None:
        aware_utc = dt_utc.astimezone(timezone.utc)
    else:
        aware_utc = dt_utc.replace(tzinfo=timezone.utc)
    tz = get_tz(target_tz)
    return aware_utc.astimezone(tz).replace(tzinfo=None)


def local_naive_to_aware_iso(dt_local: datetime, tz_name: Optional[str] = None) -> str:
    """Attaches timezone offset to a local naive datetime and returns ISO string."""
    tz = get_tz(tz_name)
    return dt_local.replace(tzinfo=tz).isoformat()


def utc_to_iso_z(dt_utc: Optional[datetime]) -> Optional[str]:
    """Serializes a naive UTC datetime to an ISO-8601 string with Z suffix."""
    if dt_utc is None:
        return None
    if dt_utc.tzinfo is not None:
        return dt_utc.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return dt_utc.isoformat() + "Z"


def format_in_timezone(dt_utc: Optional[datetime], tz_name: Optional[str] = None, fmt: str = "%I:%M %p, %d %b") -> str:
    """Formats a stored UTC datetime in the user's configured timezone."""
    if dt_utc is None:
        return ""
    local_dt = utc_to_local_naive(dt_utc, tz_name)
    tz_label = "IST" if (tz_name or DEFAULT_TIMEZONE) == "Asia/Kolkata" else (tz_name or "UTC")
    return f"{local_dt.strftime(fmt)} ({tz_label})"
