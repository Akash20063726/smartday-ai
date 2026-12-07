import base64
import hashlib
import json
import logging
import re
from typing import Any, Dict, List, Optional, Tuple
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from py_vapid import Vapid
from py_vapid.utils import b64urlencode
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


_BASE64_ANY_RE = re.compile(r"^[A-Za-z0-9\-_+/=]+$")


def _decode_base64_or_hex(cleaned: str) -> bytes:
    """Decodes hex (64 or 130 chars), base64url, or standard base64 into raw bytes."""
    if len(cleaned) in (64, 130) and all(c in "0123456789abcdefABCDEF" for c in cleaned):
        return bytes.fromhex(cleaned)
    if not _BASE64_ANY_RE.match(cleaned):
        raise ValueError("Key contains invalid non-base64 characters or formatting.")
    normalized = cleaned.replace("+", "-").replace("/", "_")
    padded = normalized + "=" * ((4 - len(normalized) % 4) % 4)
    try:
        return base64.urlsafe_b64decode(padded.encode("ascii"))
    except Exception as exc:
        raise ValueError("Key could not be decoded as valid base64url.") from exc


def _export_uncompressed_p256_b64(public_key_obj: Any) -> str:
    """Validates an ECDSA P-256 public key and exports canonical 65-byte unpadded base64url."""
    if not isinstance(public_key_obj, ec.EllipticCurvePublicKey) or not isinstance(
        public_key_obj.curve, ec.SECP256R1
    ):
        raise ValueError("VAPID key must use the ECDSA P-256 (SECP256R1) curve.")
    pub_bytes = public_key_obj.public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    return b64urlencode(pub_bytes)


def normalize_vapid_public_key(raw_key: Optional[str]) -> str:
    """
    Validates and normalizes VAPID_PUBLIC_KEY into the 87-char unpadded base64url
    65-byte uncompressed P-256 key expected by browser PushManager.subscribe().
    """
    cleaned = config.clean_env_secret(raw_key or "", "VAPID_PUBLIC_KEY", multiline_pem=True)
    if not cleaned:
        raise ValueError("VAPID_PUBLIC_KEY is not set.")

    upper_val = cleaned.upper()
    if "PRIVATE KEY" in upper_val:
        raise ValueError("VAPID_PUBLIC_KEY appears to contain a private key instead of a public key.")

    if "BEGIN" in upper_val:
        try:
            pub_obj = serialization.load_pem_public_key(cleaned.encode("utf-8"))
        except Exception as exc:
            raise ValueError("VAPID_PUBLIC_KEY PEM format is invalid.") from exc
        return _export_uncompressed_p256_b64(pub_obj)

    raw_bytes = _decode_base64_or_hex(cleaned)
    if len(raw_bytes) == 32:
        raise ValueError(
            "VAPID_PUBLIC_KEY decoded to 32 bytes (looks like a private key instead of a 65-byte uncompressed public key)."
        )

    if len(raw_bytes) in (33, 65):
        try:
            pub_obj = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw_bytes)
        except Exception as exc:
            raise ValueError("VAPID_PUBLIC_KEY is not a valid P-256 curve point (expected 0x04-prefixed 65-byte key).") from exc
        return _export_uncompressed_p256_b64(pub_obj)

    try:
        pub_obj = serialization.load_der_public_key(raw_bytes)
        return _export_uncompressed_p256_b64(pub_obj)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(
            f"VAPID_PUBLIC_KEY has invalid length ({len(raw_bytes)} bytes; expected 65 uncompressed P-256 bytes)."
        ) from exc


def _load_vapid_instance() -> Vapid:
    key_str = config.clean_env_secret(config.VAPID_PRIVATE_KEY, "VAPID_PRIVATE_KEY", multiline_pem=True)
    if not key_str:
        raise ValueError("VAPID_PRIVATE_KEY is not configured.")
    if "PUBLIC KEY" in key_str.upper():
        raise ValueError("VAPID_PRIVATE_KEY appears to contain a public key instead of a private key.")

    if "BEGIN" in key_str:
        vapid = Vapid.from_pem(key_str.encode("utf-8"))
    else:
        raw_bytes = _decode_base64_or_hex(key_str)
        if len(raw_bytes) == 65:
            raise ValueError(
                "VAPID_PRIVATE_KEY decoded to 65 bytes (looks like a public key instead of a 32-byte private key)."
            )
        if len(raw_bytes) == 32:
            pk = ec.derive_private_key(int.from_bytes(raw_bytes, "big"), ec.SECP256R1())
            vapid = Vapid(pk)
        else:
            pk = serialization.load_der_private_key(raw_bytes, password=None)
            vapid = Vapid(pk)

    if not isinstance(vapid.private_key, ec.EllipticCurvePrivateKey) or not isinstance(
        vapid.private_key.curve, ec.SECP256R1
    ):
        raise ValueError("VAPID_PRIVATE_KEY must be an ECDSA P-256 (SECP256R1) private key.")
    return vapid


def validate_vapid_configuration() -> Dict[str, Any]:
    """
    Verifies VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY format, length, curve, and pair matching.
    Never includes private key contents in errors or return payloads.
    """
    pub_raw = config.clean_env_secret(config.VAPID_PUBLIC_KEY, "VAPID_PUBLIC_KEY", multiline_pem=True)
    priv_raw = config.clean_env_secret(config.VAPID_PRIVATE_KEY, "VAPID_PRIVATE_KEY", multiline_pem=True)

    if not pub_raw and not priv_raw:
        return {
            "valid": False,
            "public_key": None,
            "error": "VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY are not set on the server.",
        }
    if not pub_raw:
        return {"valid": False, "public_key": None, "error": "VAPID_PUBLIC_KEY is missing on the server."}
    if not priv_raw:
        return {"valid": False, "public_key": None, "error": "VAPID_PRIVATE_KEY is missing on the server."}

    try:
        canonical_pub = normalize_vapid_public_key(pub_raw)
    except Exception as exc:
        return {"valid": False, "public_key": None, "error": str(exc)}

    try:
        vapid = _load_vapid_instance()
        expected_pub = _export_uncompressed_p256_b64(vapid.public_key)
    except ValueError as exc:
        return {"valid": False, "public_key": None, "error": str(exc)}
    except Exception:
        return {"valid": False, "public_key": None, "error": "VAPID_PRIVATE_KEY format is invalid."}

    if expected_pub != canonical_pub:
        return {
            "valid": False,
            "public_key": None,
            "error": "VAPID_PUBLIC_KEY does not match VAPID_PRIVATE_KEY. Ensure both come from the same generated keypair.",
        }

    return {"valid": True, "public_key": canonical_pub, "error": None}


def is_vapid_configured() -> bool:
    return validate_vapid_configuration()["valid"]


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
    diag = validate_vapid_configuration()
    if not diag["valid"]:
        return False, diag["error"] or "VAPID keys are not configured properly on the server.", False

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
