import hashlib
import json
import logging
from typing import Any, Dict, List, Optional, Tuple
from py_vapid import Vapid
from pywebpush import WebPushException, webpush
from sqlalchemy.orm import Session

from .. import config
from ..models import PushSubscription
from ..schemas import PushSubscriptionIn
from ..timezone_utils import utc_now

logger = logging.getLogger("smartday.push")


def compute_endpoint_hash(endpoint: str) -> str:
    return hashlib.sha256(endpoint.encode("utf-8")).hexdigest()


def detect_platform(user_agent: str, explicit_platform: Optional[str] = None) -> str:
    if explicit_platform and explicit_platform.strip():
        return explicit_platform.strip().lower()[:64]
    ua = (user_agent or "").lower()
    if "android" in ua:
        return "android"
    if "iphone" in ua or "ipad" in ua:
        return "ios"
    if "windows" in ua:
        return "windows"
    if "mac os" in ua or "macintosh" in ua:
        return "macos"
    if "linux" in ua:
        return "linux"
    return "unknown"


def infer_device_label(user_agent: str, explicit_label: Optional[str] = None) -> str:
    if explicit_label and explicit_label.strip():
        return explicit_label.strip()[:120]
    ua = (user_agent or "").lower()
    os_name = "Device"
    if "android" in ua:
        os_name = "Android"
    elif "windows" in ua:
        os_name = "Windows 11/10"
    elif "iphone" in ua or "ipad" in ua:
        os_name = "iOS"
    elif "macintosh" in ua or "mac os" in ua:
        os_name = "macOS"
    elif "linux" in ua:
        os_name = "Linux"

    browser = "Browser"
    if "edg/" in ua:
        browser = "Edge"
    elif "chrome/" in ua and "edg/" not in ua:
        browser = "Chrome"
    elif "firefox/" in ua:
        browser = "Firefox"
    elif "safari/" in ua and "chrome/" not in ua:
        browser = "Safari"

    return f"{os_name} ({browser})"


def is_vapid_configured() -> bool:
    return bool(config.VAPID_PUBLIC_KEY and config.VAPID_PRIVATE_KEY)


def _load_vapid_instance():
    key_str = config.VAPID_PRIVATE_KEY
    if not key_str:
        raise ValueError("VAPID_PRIVATE_KEY is not configured")
    if "BEGIN" in key_str:
        return Vapid.from_pem(key_str.encode("utf-8"))
    return Vapid.from_string(key_str)


def upsert_subscription(
    user_id: int,
    body: PushSubscriptionIn,
    user_agent: str,
    db: Session,
) -> PushSubscription:
    """Creates or updates a PushSubscription for the authenticated user."""
    ep_hash = compute_endpoint_hash(body.endpoint)
    platform = detect_platform(user_agent, body.platform)
    device_label = infer_device_label(user_agent, body.device_label)

    existing = db.query(PushSubscription).filter(
        PushSubscription.endpoint_hash == ep_hash
    ).first()

    now = utc_now()
    if existing:
        existing.user_id = user_id
        existing.endpoint = body.endpoint
        existing.p256dh = body.keys.p256dh
        existing.auth = body.keys.auth
        existing.user_agent = (user_agent or "")[:512]
        existing.platform = platform
        existing.device_label = device_label
        existing.is_active = True
        existing.failure_count = 0
        existing.updated_at = now
        db.commit()
        db.refresh(existing)
        return existing

    sub = PushSubscription(
        user_id=user_id,
        endpoint=body.endpoint,
        endpoint_hash=ep_hash,
        p256dh=body.keys.p256dh,
        auth=body.keys.auth,
        user_agent=(user_agent or "")[:512],
        platform=platform,
        device_label=device_label,
        is_active=True,
        failure_count=0,
        created_at=now,
        updated_at=now,
    )
    db.add(sub)
    db.commit()
    db.refresh(sub)
    return sub


def unsubscribe_device(user_id: int, endpoint: Optional[str], db: Session) -> int:
    """Removes subscription(s) belonging to the authenticated user."""
    query = db.query(PushSubscription).filter(PushSubscription.user_id == user_id)
    if endpoint:
        ep_hash = compute_endpoint_hash(endpoint)
        query = query.filter(PushSubscription.endpoint_hash == ep_hash)
    deleted = query.delete(synchronize_session=False)
    db.commit()
    return deleted


def delete_subscription_by_id(user_id: int, subscription_id: int, db: Session) -> bool:
    sub = db.query(PushSubscription).filter(
        PushSubscription.id == subscription_id,
        PushSubscription.user_id == user_id,
    ).first()
    if not sub:
        return False
    db.delete(sub)
    db.commit()
    return True


def list_user_subscriptions(user_id: int, db: Session, active_only: bool = True) -> List[PushSubscription]:
    q = db.query(PushSubscription).filter(PushSubscription.user_id == user_id)
    if active_only:
        q = q.filter(PushSubscription.is_active == True)  # noqa: E712
    return q.order_by(PushSubscription.created_at.desc()).all()


def send_push_to_subscription(
    sub: PushSubscription,
    payload: Dict[str, Any],
    db: Session,
) -> Tuple[bool, str, bool]:
    """
    Sends a single Web Push payload via pywebpush.
    Returns (success, detail_message, is_retryable).
    Expired (404/410) subscriptions are safely deleted from the database.
    """
    if not is_vapid_configured():
        return False, "VAPID keys are not configured on the server.", False

    subscription_info = {
        "endpoint": sub.endpoint,
        "keys": {
            "p256dh": sub.p256dh,
            "auth": sub.auth,
        },
    }

    try:
        vapid = _load_vapid_instance()
        webpush(
            subscription_info=subscription_info,
            data=json.dumps(payload),
            vapid_private_key=vapid,
            vapid_claims={"sub": config.VAPID_CLAIMS_EMAIL},
            ttl=3600,
            timeout=10,
        )
        sub.last_used_at = utc_now()
        sub.failure_count = 0
        db.commit()
        return True, "delivered", False

    except WebPushException as exc:
        status_code = exc.response.status_code if exc.response is not None else None
        err_str = str(exc)

        # 404 Not Found / 410 Gone means subscription has expired or was revoked by browser/OS
        if status_code in (404, 410):
            logger.warning("Push subscription %s expired (HTTP %s). Removing safely.", sub.id, status_code)
            db.delete(sub)
            db.commit()
            return False, f"Subscription expired (HTTP {status_code}) and removed", False

        sub.failure_count = (sub.failure_count or 0) + 1
        if status_code in (400, 401, 403):
            logger.error("Permanent WebPush error for sub %s (HTTP %s): %s", sub.id, status_code, err_str)
            db.commit()
            return False, f"Push rejected (HTTP {status_code}): {err_str}", False

        logger.warning("Transient WebPush failure for sub %s (status=%s): %s", sub.id, status_code, err_str)
        db.commit()
        return False, f"Transient push failure: {err_str}", True

    except Exception as exc:
        sub.failure_count = (sub.failure_count or 0) + 1
        db.commit()
        logger.exception("Unexpected error sending WebPush to sub %s: %s", sub.id, exc)
        return False, str(exc), True


def send_push_to_user(
    user_id: int,
    payload: Dict[str, Any],
    db: Session,
) -> Dict[str, Any]:
    """
    Sends a Web Push notification to all active device subscriptions of a user.
    Aggregates delivery summary without cross-user leakage.
    """
    subs = list_user_subscriptions(user_id, db, active_only=True)
    if not subs:
        return {"total": 0, "sent": 0, "expired_removed": 0, "failed": 0, "retryable": False, "errors": []}

    sent = 0
    expired_removed = 0
    failed = 0
    any_retryable = False
    errors: List[str] = []

    for sub in subs:
        ok, msg, retryable = send_push_to_subscription(sub, payload, db)
        if ok:
            sent += 1
        elif "expired" in msg.lower():
            expired_removed += 1
            errors.append(msg)
        else:
            failed += 1
            if retryable:
                any_retryable = True
            errors.append(msg)

    return {
        "total": len(subs),
        "sent": sent,
        "expired_removed": expired_removed,
        "failed": failed,
        "retryable": any_retryable and sent == 0,
        "errors": errors,
    }
