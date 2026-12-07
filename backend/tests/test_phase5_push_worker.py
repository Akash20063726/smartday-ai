import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
import pytest
from fastapi.testclient import TestClient
from pywebpush import WebPushException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app import config
from app.main import app
from app.database import Base, get_db
from app.models import Notification, PushSubscription, Task, User, UserSettings
from scripts.generate_vapid import generate_vapid_keypair
from app.services import worker_service
from app.agents import coordinator_agent
from app.timezone_utils import utc_now

SQLALCHEMY_DATABASE_URL = "sqlite:///:memory:"
engine = create_engine(
    SQLALCHEMY_DATABASE_URL,
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


@pytest.fixture(scope="function")
def db_session():
    Base.metadata.create_all(bind=engine)
    db = TestingSessionLocal()
    try:
        yield db
    finally:
        db.close()
        Base.metadata.drop_all(bind=engine)


@pytest.fixture(scope="function")
def client(db_session):
    def override_get_db():
        try:
            yield db_session
        finally:
            pass

    app.dependency_overrides[get_db] = override_get_db
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture(scope="function")
def vapid_keys(monkeypatch):
    pub, priv = generate_vapid_keypair()
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", pub)
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", priv)
    monkeypatch.setattr(config, "VAPID_CLAIMS_EMAIL", "mailto:test@smartday.ai")
    return pub, priv


def _register_user(client, name, email, password="Password123!"):
    res = client.post("/api/auth/register", json={
        "full_name": name,
        "email": email,
        "password": password,
    })
    assert res.status_code == 201
    data = res.json()
    return data["user"], data["access_token"]


def _make_sub_payload(suffix, platform="windows", label="Windows 11 — Chrome"):
    return {
        "endpoint": f"https://fcm.googleapis.com/fcm/send/test-endpoint-{suffix}",
        "keys": {
            "p256dh": "BNcRdreALRFXTkOOUHK1EtK2wtaz5Ry4YfYCA_0QTpQtUbVlUls0VJXg7A8u-Ts1XbjhazAkj7I99e8QcYP7DkM",
            "auth": "tBHItJI5svbpez7KI4CCXg",
        },
        "device_label": label,
        "platform": platform,
    }


def test_p5_1_health_pwa_manifest_and_sw_routes(client, vapid_keys):
    """Health endpoint, Service Worker, PWA Manifest, Icons, and VAPID public key (no private leak)."""
    pub, priv = vapid_keys

    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"
    assert health.json()["database"] == "connected"
    assert health.json()["vapid_configured"] is True

    sw = client.get("/sw.js")
    assert sw.status_code == 200
    assert "showNotification" in sw.text
    assert sw.headers.get("service-worker-allowed") == "/"

    manifest = client.get("/manifest.webmanifest")
    assert manifest.status_code == 200
    mdata = manifest.json()
    assert mdata["short_name"] == "SmartDay AI"
    assert mdata["start_url"] == "/dashboard.html"

    assert client.get("/icons/icon-192.png").status_code == 200
    assert client.get("/icons/icon-512.png").status_code == 200

    vapid_res = client.get("/api/push/vapid-public-key")
    assert vapid_res.status_code == 200
    assert vapid_res.json()["public_key"] == pub
    assert priv not in vapid_res.text


def test_p5_2_subscribe_multidevice_and_test_push(client, db_session, vapid_keys, monkeypatch):
    """User can subscribe Windows & Android devices, check status, and trigger test push via pywebpush."""
    user, token = _register_user(client, "Akash", "akash@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    # Subscribe Windows 11 + Android Chrome for the same user
    res_win = client.post("/api/push/subscribe", json=_make_sub_payload("win-1", "windows", "Windows 11 — Edge"), headers=headers)
    assert res_win.status_code == 201
    res_and = client.post("/api/push/subscribe", json=_make_sub_payload("and-1", "android", "Android — Chrome"), headers=headers)
    assert res_and.status_code == 201

    status_res = client.get("/api/push/status", headers=headers)
    assert status_res.status_code == 200
    sdata = status_res.json()
    assert sdata["active_subscription_count"] == 2
    platforms = {s["platform"] for s in sdata["subscriptions"]}
    assert platforms == {"windows", "android"}

    sent_calls = []

    def fake_webpush(subscription_info, data, vapid_private_key, vapid_claims, **kwargs):
        sent_calls.append({
            "endpoint": subscription_info["endpoint"],
            "payload": json.loads(data),
            "claims": vapid_claims,
        })
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr("app.services.push_service.webpush", fake_webpush)

    test_res = client.post("/api/push/test", headers=headers)
    assert test_res.status_code == 200
    assert test_res.json()["sent"] == 2
    assert len(sent_calls) == 2
    assert {c["endpoint"] for c in sent_calls} == {
        "https://fcm.googleapis.com/fcm/send/test-endpoint-win-1",
        "https://fcm.googleapis.com/fcm/send/test-endpoint-and-1",
    }


def test_p5_3_worker_sends_push_when_webpage_closed_and_prevents_duplicates(client, db_session, vapid_keys, monkeypatch):
    """Persistent worker delivers due deadline reminders independently, across 2 devices, with no duplicates."""
    user, token = _register_user(client, "Worker Test", "worker@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    client.post("/api/push/subscribe", json=_make_sub_payload("win-2", "windows"), headers=headers)
    client.post("/api/push/subscribe", json=_make_sub_payload("and-2", "android"), headers=headers)

    # Create a task with a DEADLINE 5 min from now (UTC) and 10 min reminder -> due immediately!
    due_deadline = utc_now() + timedelta(minutes=5)
    t_res = client.post("/api/tasks", json={
        "title": "Submit OS Lab Report",
        "deadline": due_deadline.isoformat() + "Z",
        "reminder_minutes": 10,
    }, headers=headers)
    assert t_res.status_code == 201
    task_id = t_res.json()["task"]["id"]

    sent_calls = []

    def fake_webpush(subscription_info, data, vapid_private_key, vapid_claims, **kwargs):
        sent_calls.append((subscription_info["endpoint"], json.loads(data)))
        return SimpleNamespace(status_code=201)

    monkeypatch.setattr("app.services.push_service.webpush", fake_webpush)

    # Worker runs independently (even when browser is closed and /poll is never called)
    stats1 = worker_service.process_due_reminders(db_session)
    assert stats1["sent"] == 1
    assert len(sent_calls) == 2
    assert "Submit OS Lab Report" in sent_calls[0][1]["title"]

    notif = db_session.query(Notification).filter(Notification.task_id == task_id).first()
    assert notif.push_status == "sent"
    assert notif.status == "delivered"
    assert notif.push_sent_at is not None

    # Running worker again must NOT send duplicate notifications
    stats2 = worker_service.process_due_reminders(db_session)
    assert stats2["sent"] == 0
    assert len(sent_calls) == 2


def test_p5_4_overdue_recovery_after_worker_restart(client, db_session, vapid_keys, monkeypatch):
    """Overdue pending reminders and stale processing locks are recovered on worker restart."""
    user, token = _register_user(client, "Restart Recovery", "restart@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    client.post("/api/push/subscribe", json=_make_sub_payload("rec-1", "windows"), headers=headers)

    # Overdue reminder from 30 minutes ago (missed while worker was offline)
    overdue_notif = Notification(
        user_id=user["id"],
        title="Missed Alert",
        message="Was due 30m ago",
        notification_type="deadline",
        scheduled_notification_time=utc_now() - timedelta(minutes=30),
        status="pending",
        push_status="pending",
    )
    # Stale processing reminder (crashed worker lease expired 5 minutes ago)
    stale_notif = Notification(
        user_id=user["id"],
        title="Recovered Crash Alert",
        message="Worker crashed before completing delivery",
        notification_type="reminder",
        scheduled_notification_time=utc_now() - timedelta(minutes=10),
        status="pending",
        push_status="processing",
        next_retry_at=utc_now() - timedelta(minutes=5),
    )
    db_session.add_all([overdue_notif, stale_notif])
    db_session.commit()

    delivered = []
    monkeypatch.setattr(
        "app.services.push_service.webpush",
        lambda subscription_info, data, **kw: delivered.append(json.loads(data)["title"]) or SimpleNamespace(status_code=201),
    )

    stats = worker_service.process_due_reminders(db_session)
    assert stats["sent"] == 2
    assert set(delivered) == {"Missed Alert", "Recovered Crash Alert"}


def test_p5_5_deadline_change_and_task_completion_updates_reminders(client, db_session, vapid_keys, monkeypatch):
    """Changing a deadline updates the reminder; completing a task cancels pending reminders."""
    user, token = _register_user(client, "Deadline Sync", "deadline@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    client.post("/api/push/subscribe", json=_make_sub_payload("dl-1", "android"), headers=headers)

    dl1 = utc_now() + timedelta(days=1)
    t_res = client.post("/api/tasks", json={
        "title": "AI Mini Project Viva",
        "deadline": dl1.isoformat() + "Z",
        "reminder_minutes": 15,
    }, headers=headers)
    task_id = t_res.json()["task"]["id"]

    notif = db_session.query(Notification).filter(
        Notification.task_id == task_id,
        Notification.notification_type == "deadline",
    ).first()
    assert notif is not None
    assert notif.scheduled_notification_time == dl1 - timedelta(minutes=15)

    # Change deadline to 2 days later with 30 min reminder
    dl2 = utc_now() + timedelta(days=2, hours=3)
    up_res = client.put(f"/api/tasks/{task_id}", json={
        "deadline": dl2.isoformat() + "Z",
        "reminder_minutes": 30,
    }, headers=headers)
    assert up_res.status_code == 200
    db_session.refresh(notif)
    assert notif.scheduled_notification_time == dl2 - timedelta(minutes=30)
    assert "30 min" in notif.message

    # Complete task -> pending reminder must be cancelled and worker must NOT send it
    comp_res = client.patch(f"/api/tasks/{task_id}/complete", headers=headers)
    assert comp_res.status_code == 200
    db_session.refresh(notif)
    assert notif.status == "cancelled"
    assert notif.push_status == "cancelled"

    sent = []
    monkeypatch.setattr("app.services.push_service.webpush", lambda **kw: sent.append(kw))
    worker_service.process_due_reminders(db_session, now=dl2)
    assert len(sent) == 0


def test_p5_6_user_isolation_for_push_and_reminders(client, db_session, vapid_keys, monkeypatch):
    """Different users never receive each other's reminders or delete each other's subscriptions."""
    u1, t1 = _register_user(client, "User A", "ua@example.com")
    u2, t2 = _register_user(client, "User B", "ub@example.com")

    sub1 = client.post("/api/push/subscribe", json=_make_sub_payload("ua-win", "windows"), headers={"Authorization": f"Bearer {t1}"}).json()
    client.post("/api/push/subscribe", json=_make_sub_payload("ub-and", "android"), headers={"Authorization": f"Bearer {t2}"})

    # User B cannot delete User A's subscription
    del_attempt = client.delete(f"/api/push/subscriptions/{sub1['id']}", headers={"Authorization": f"Bearer {t2}"})
    assert del_attempt.status_code == 404

    # User A schedules an immediate reminder
    dl = utc_now() + timedelta(minutes=2)
    client.post("/api/tasks", json={
        "title": "User A Private Task",
        "deadline": dl.isoformat() + "Z",
        "reminder_minutes": 10,
    }, headers={"Authorization": f"Bearer {t1}"})

    sent_endpoints = []
    monkeypatch.setattr(
        "app.services.push_service.webpush",
        lambda subscription_info, **kw: sent_endpoints.append(subscription_info["endpoint"]) or SimpleNamespace(status_code=201),
    )

    worker_service.process_due_reminders(db_session)
    assert sent_endpoints == ["https://fcm.googleapis.com/fcm/send/test-endpoint-ua-win"]


def test_p5_7_expired_subscription_removed_and_bounded_retries(client, db_session, vapid_keys, monkeypatch):
    """410 Gone removes expired subscription safely; transient errors use bounded retries without infinite loop."""
    user, token = _register_user(client, "Retry Tester", "retry@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    client.post("/api/push/subscribe", json=_make_sub_payload("expired-ep", "windows"), headers=headers)
    client.post("/api/push/subscribe", json=_make_sub_payload("flaky-ep", "android"), headers=headers)

    # First test expired 410 removal on expired-ep while flaky-ep raises 503 transient error
    def fake_webpush_fail(subscription_info, **kw):
        ep = subscription_info["endpoint"]
        if "expired-ep" in ep:
            raise WebPushException("Gone", response=SimpleNamespace(status_code=410, text="Gone"))
        raise WebPushException("Service Unavailable", response=SimpleNamespace(status_code=503, text="Unavailable"))

    monkeypatch.setattr("app.services.push_service.webpush", fake_webpush_fail)

    notif = Notification(
        user_id=user["id"],
        title="Retry Task",
        message="Testing bounded retries",
        notification_type="reminder",
        scheduled_notification_time=utc_now() - timedelta(minutes=1),
        status="pending",
        push_status="pending",
        max_retries=2,
    )
    db_session.add(notif)
    db_session.commit()

    # Attempt 1: expired-ep removed, flaky-ep causes retry_pending (retry_count = 1)
    s1 = worker_service.process_due_reminders(db_session, now=utc_now())
    assert s1["retried"] == 1
    db_session.refresh(notif)
    assert notif.push_status == "retry_pending"
    assert notif.retry_count == 1
    # Expired subscription must have been removed
    remaining_subs = db_session.query(PushSubscription).filter(PushSubscription.user_id == user["id"]).all()
    assert len(remaining_subs) == 1
    assert "flaky-ep" in remaining_subs[0].endpoint

    # Attempt 2 (when next_retry_at arrives): reaches max_retries=2 -> permanently marked 'failed'
    s2 = worker_service.process_due_reminders(db_session, now=notif.next_retry_at + timedelta(seconds=1))
    assert s2["failed"] == 1
    db_session.refresh(notif)
    assert notif.push_status == "failed"
    assert notif.retry_count == 2

    # Attempt 3: must NOT be processed again (no infinite loop)
    s3 = worker_service.process_due_reminders(db_session, now=utc_now() + timedelta(hours=1))
    assert s3["scanned"] == 0


def test_p5_8_disabled_notifications_and_asia_kolkata_timezone(client, db_session, vapid_keys, monkeypatch):
    """Disabled notification preferences skip push; naive timestamps interpret Asia/Kolkata and store UTC."""
    user, token = _register_user(client, "IST User", "ist@example.com")
    headers = {"Authorization": f"Bearer {token}"}
    client.post("/api/push/subscribe", json=_make_sub_payload("ist-1", "windows"), headers=headers)

    # Naive 18:30 (Asia/Kolkata = UTC+05:30) should store as 13:00 UTC
    t_res = client.post("/api/tasks", json={
        "title": "IST Evening Task",
        "start_time": "2026-12-10T18:30:00",
        "reminder_minutes": 10,
    }, headers=headers)
    assert t_res.status_code == 201
    task = db_session.get(Task, t_res.json()["task"]["id"])
    assert task.start_time == datetime(2026, 12, 10, 13, 0, 0)

    # Disable notifications in user settings
    client.put("/api/settings", json={
        "sound_enabled": True,
        "sound_volume": 0.8,
        "notification_enabled": False,
        "reminder_minutes": 10,
        "work_start_hour": 8,
        "work_end_hour": 20,
        "timezone": "Asia/Kolkata",
        "theme": "light",
    }, headers=headers)

    sent = []
    monkeypatch.setattr("app.services.push_service.webpush", lambda **kw: sent.append(kw))
    worker_service.process_due_reminders(db_session, now=datetime(2026, 12, 10, 12, 55, 0))
    assert len(sent) == 0

    notif = db_session.query(Notification).filter(Notification.task_id == task.id).first()
    assert notif.push_status == "skipped"


def test_p5_9_seven_agents_coordinator_preserved(client):
    """All seven agents (including Coordinator Agent) operate properly on user dashboard & assistant."""
    user, token = _register_user(client, "Agent User", "agents@example.com")
    headers = {"Authorization": f"Bearer {token}"}

    t_res = client.post("/api/tasks", json={
        "title": "Coordinator Verification Task",
        "priority": "high",
        "duration_minutes": 45,
        "deadline": (utc_now() + timedelta(hours=5)).isoformat() + "Z",
    }, headers=headers)
    assert t_res.status_code == 201

    dash = client.get("/api/dashboard", headers=headers)
    assert dash.status_code == 200
    ddata = dash.json()
    assert ddata["timezone"] == "Asia/Kolkata"
    assert len(ddata["ranked"]) == 1
    assert len(ddata["schedule"]) == 1

    chat = client.post("/api/assistant/chat", json={"message": "How do the 7 agents work?"}, headers=headers)
    assert chat.status_code == 200
    assert "Coordinator Agent" in chat.json()["reply"]


def test_p5_10_vapid_normalization_variants(client, monkeypatch):
    """Quotes, whitespace, KEY= prefix, PEM, and SPKI DER VAPID formats normalize to 65-byte base64url."""
    import base64
    from cryptography.hazmat.primitives import serialization
    from py_vapid import Vapid

    pub, priv = generate_vapid_keypair()
    v = Vapid.from_string(priv)
    der_pub = v.public_key.public_bytes(serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo)
    pem_pub = v.public_key.public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo).decode()
    pem_priv = v.private_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    ).decode()
    der_b64 = base64.b64encode(der_pub).decode()

    # Case 1: Quoted, whitespace, KEY= prefix, padded standard base64
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", f' VAPID_PUBLIC_KEY="{pub}=" \n')
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", f" 'VAPID_PRIVATE_KEY={priv}' ")
    res1 = client.get("/api/push/vapid-public-key")
    assert res1.status_code == 200
    assert res1.json()["configured"] is True
    assert res1.json()["public_key"] == pub
    assert res1.json()["key_length_bytes"] == 65
    assert priv not in res1.text

    # Case 2: SPKI DER public key (91 bytes -> 65 bytes X9.62) + PEM private key with literal \n
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", der_b64)
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", pem_priv.replace("\n", "\\n"))
    res2 = client.get("/api/push/vapid-public-key")
    assert res2.status_code == 200
    assert res2.json()["configured"] is True
    assert res2.json()["public_key"] == pub

    # Case 3: PEM public key
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", pem_pub)
    res3 = client.get("/api/push/vapid-public-key")
    assert res3.status_code == 200
    assert res3.json()["configured"] is True
    assert res3.json()["public_key"] == pub


def test_p5_11_vapid_rejects_swapped_mismatched_and_invalid_keys(client, monkeypatch):
    """Swapped keys, mismatched pairs, and invalid strings fail safely without leaking secrets."""
    pub1, priv1 = generate_vapid_keypair()
    pub2, priv2 = generate_vapid_keypair()

    # Swapped keys (32-byte private key placed in VAPID_PUBLIC_KEY)
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", priv1)
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", pub1)
    swapped = client.get("/api/push/vapid-public-key")
    assert swapped.status_code == 200
    sdata = swapped.json()
    assert sdata["configured"] is False
    assert sdata["public_key"] is None
    assert "32 bytes" in sdata["error"]
    assert priv1 not in swapped.text

    # Mismatched keypair
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", pub1)
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", priv2)
    mismatch = client.get("/api/push/vapid-public-key")
    assert mismatch.status_code == 200
    mdata = mismatch.json()
    assert mdata["configured"] is False
    assert mdata["public_key"] is None
    assert "does not match" in mdata["error"]
    assert priv2 not in mismatch.text

    # Placeholder / garbage string
    monkeypatch.setattr(config, "VAPID_PUBLIC_KEY", "your_vapid_public_key_here")
    monkeypatch.setattr(config, "VAPID_PRIVATE_KEY", priv1)
    bad = client.get("/api/push/vapid-public-key")
    assert bad.status_code == 200
    assert bad.json()["configured"] is False
    assert bad.json()["public_key"] is None
    assert priv1 not in bad.text
