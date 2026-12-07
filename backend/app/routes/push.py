from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session

from .. import config
from ..auth import get_current_user
from ..database import get_db
from ..models import User, UserSettings
from ..schemas import PushSubscriptionIn, PushSubscriptionOut, PushUnsubscribeIn
from ..services import push_service
from ..timezone_utils import format_in_timezone, utc_now

router = APIRouter(prefix="/api/push", tags=["push"])


@router.get("/vapid-public-key")
def get_vapid_public_key():
    """Exposes only the validated canonical base64url VAPID public key (never the private key)."""
    diag = push_service.validate_vapid_configuration()
    return {
        "configured": diag["valid"],
        "public_key": diag["public_key"] if diag["valid"] else None,
        "key_length_bytes": 65 if diag["valid"] else 0,
        "error": diag["error"],
    }


@router.get("/status")
def get_push_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns Web Push status and registered devices for the authenticated user."""
    settings = db.query(UserSettings).filter(UserSettings.user_id == current_user.id).first()
    subs = push_service.list_user_subscriptions(current_user.id, db, active_only=True)
    diag = push_service.validate_vapid_configuration()
    return {
        "vapid_configured": diag["valid"],
        "vapid_error": diag["error"],
        "notification_enabled": settings.notification_enabled if settings else True,
        "active_subscription_count": len(subs),
        "subscriptions": [PushSubscriptionOut.model_validate(s).model_dump(mode="json") for s in subs],
    }


@router.post("/subscribe", response_model=PushSubscriptionOut, status_code=status.HTTP_201_CREATED)
def subscribe_push(
    body: PushSubscriptionIn,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Saves or refreshes a Web Push subscription for the authenticated user's browser/device."""
    user_agent = request.headers.get("User-Agent", "")
    sub = push_service.upsert_subscription(current_user.id, body, user_agent, db)

    # Ensure user notification preference is enabled when subscribing
    settings = db.query(UserSettings).filter(UserSettings.user_id == current_user.id).first()
    if settings and not settings.notification_enabled:
        settings.notification_enabled = True
        db.commit()

    return sub


@router.post("/unsubscribe")
@router.delete("/unsubscribe")
def unsubscribe_push(
    body: PushUnsubscribeIn = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Removes a device subscription (or all user subscriptions if endpoint is omitted)."""
    endpoint = body.endpoint if body else None
    deleted = push_service.unsubscribe_device(current_user.id, endpoint, db)
    return {"ok": True, "deleted_count": deleted}


@router.delete("/subscriptions/{subscription_id}")
def delete_push_device(
    subscription_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deletes a specific registered device subscription belonging to the authenticated user."""
    if not push_service.delete_subscription_by_id(current_user.id, subscription_id, db):
        raise HTTPException(status_code=404, detail="Subscription not found")
    return {"ok": True}


@router.post("/test")
def send_test_push(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Sends a real test push notification via pywebpush to all subscribed devices of the user."""
    diag = push_service.validate_vapid_configuration()
    if not diag["valid"]:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=diag["error"] or "VAPID keys are not configured on the server. Set VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY.",
        )

    settings = db.query(UserSettings).filter(UserSettings.user_id == current_user.id).first()
    if settings and not settings.notification_enabled:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Notifications are disabled in your preferences. Enable notifications first.",
        )

    tz_name = settings.timezone if settings else "Asia/Kolkata"
    now_str = format_in_timezone(utc_now(), tz_name)

    payload = {
        "title": "SmartDay AI — Test Push Notification",
        "body": f"System-level notifications are active for {current_user.full_name} ({now_str}).",
        "tag": f"smartday-test-{current_user.id}",
        "url": "/dashboard.html",
        "notification_type": "system",
    }

    result = push_service.send_push_to_user(current_user.id, payload, db)
    if result["total"] == 0:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No active device push subscriptions found for your account. Click 'Enable Notifications' first.",
        )

    return {"ok": result["sent"] > 0, **result}
