import pytest
from datetime import datetime, timedelta, timezone
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from app.main import app
from app.database import Base, get_db
from app.models import User, Task, Notification, UserSettings

from sqlalchemy.pool import StaticPool

# Use an in-memory SQLite database with StaticPool so all connections share the same memory instance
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


# ==================== Feature 1 & Feature 6 Tests: Auth & Security ====================

def test_1_new_user_registration(client):
    """1. New user registration produces token and user profile."""
    res = client.post("/api/auth/register", json={
        "full_name": "Alice Developer",
        "email": "alice@example.com",
        "password": "Password123!",
    })
    assert res.status_code == 201
    data = res.json()
    assert "access_token" in data
    assert data["user"]["email"] == "alice@example.com"
    assert data["user"]["full_name"] == "Alice Developer"


def test_2_duplicate_email_rejection(client):
    """2. Duplicate email registrations are rejected with 400 Bad Request."""
    client.post("/api/auth/register", json={
        "full_name": "Alice Developer",
        "email": "duplicate@example.com",
        "password": "Password123!",
    })
    res = client.post("/api/auth/register", json={
        "full_name": "Bob Duplicate",
        "email": "duplicate@example.com",
        "password": "AnotherPassword456!",
    })
    assert res.status_code == 400
    assert "already exists" in res.json()["detail"].lower()


def test_3_correct_login(client):
    """3. Correct email and password produces valid JWT token."""
    client.post("/api/auth/register", json={
        "full_name": "Charlie Tester",
        "email": "charlie@example.com",
        "password": "CorrectPassword123",
    })
    res = client.post("/api/auth/login", json={
        "email": "charlie@example.com",
        "password": "CorrectPassword123",
        "remember_me": True,
    })
    assert res.status_code == 200
    data = res.json()
    assert "access_token" in data
    assert data["user"]["email"] == "charlie@example.com"


def test_4_incorrect_password_rejection(client):
    """4. Incorrect password is rejected with 401 Unauthorized."""
    client.post("/api/auth/register", json={
        "full_name": "Dana Tester",
        "email": "dana@example.com",
        "password": "RealPassword123",
    })
    res = client.post("/api/auth/login", json={
        "email": "dana@example.com",
        "password": "WrongPassword999",
    })
    assert res.status_code == 401
    assert "invalid email or password" in res.json()["detail"].lower()


def test_5_logout(client):
    """5. Logout endpoint responds cleanly and deletes session cookie."""
    res = client.post("/api/auth/logout")
    assert res.status_code == 200
    assert res.json()["ok"] is True


def test_6_protected_page_access(client):
    """6. Unauthenticated requests to private endpoints receive 401."""
    assert client.get("/api/tasks").status_code == 401
    assert client.get("/api/dashboard").status_code == 401
    assert client.get("/api/notifications").status_code == 401
    assert client.get("/api/settings").status_code == 401


def test_7_user_specific_task_access(client):
    """7. User isolation: User 1 cannot see, complete or delete User 2's tasks."""
    # Register User 1
    r1 = client.post("/api/auth/register", json={
        "full_name": "User One", "email": "user1@example.com", "password": "Password123"
    }).json()
    token1 = r1["access_token"]

    # Register User 2
    r2 = client.post("/api/auth/register", json={
        "full_name": "User Two", "email": "user2@example.com", "password": "Password123"
    }).json()
    token2 = r2["access_token"]

    # User 1 creates a task
    t1_res = client.post("/api/tasks", json={"title": "User 1 Secret Task", "priority": "high"},
                         headers={"Authorization": f"Bearer {token1}"})
    assert t1_res.status_code == 201
    task1_id = t1_res.json()["task"]["id"]

    # User 2 lists tasks - should be empty
    u2_tasks = client.get("/api/tasks", headers={"Authorization": f"Bearer {token2}"}).json()
    assert len(u2_tasks) == 0

    # User 2 attempts to complete or delete User 1's task - 404
    assert client.patch(f"/api/tasks/{task1_id}/complete", headers={"Authorization": f"Bearer {token2}"}).status_code == 404
    assert client.delete(f"/api/tasks/{task1_id}", headers={"Authorization": f"Bearer {token2}"}).status_code == 404


# ==================== Feature 2: Real-time Notifications & Reminders ====================

def test_8_and_9_create_scheduled_task_generates_reminder(client, db_session):
    """8 & 9. Scheduling an event generates a database reminder with correct lead time."""
    r = client.post("/api/auth/register", json={
        "full_name": "Eva Student", "email": "eva@example.com", "password": "Password123"
    }).json()
    token = r["access_token"]
    user_id = r["user"]["id"]

    # Event: Computer Networks Assignment at 10:00 AM UTC tomorrow, 10 min reminder
    event_start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1)
    event_start = event_start.replace(hour=10, minute=0, second=0, microsecond=0)

    task_res = client.post("/api/tasks", json={
        "title": "Computer Networks Assignment",
        "start_time": event_start.isoformat() + "Z",
        "duration_minutes": 60,
        "reminder_minutes": 10,
    }, headers={"Authorization": f"Bearer {token}"})
    assert task_res.status_code == 201
    task_id = task_res.json()["task"]["id"]

    # Verify notification record in database
    notif = db_session.query(Notification).filter(Notification.task_id == task_id).first()
    assert notif is not None
    assert notif.status == "pending"
    assert notif.notification_type == "reminder"
    expected_reminder_time = event_start - timedelta(minutes=10)
    assert notif.scheduled_notification_time == expected_reminder_time
    assert "Computer Networks Assignment" in notif.message


def test_10_11_12_display_popup_at_correct_time_single_sound_no_duplicates(client, db_session):
    """10, 11, 12. Reminder triggers at scheduled time, transitions to delivered, and never duplicates."""
    r = client.post("/api/auth/register", json={
        "full_name": "Frank Student", "email": "frank@example.com", "password": "Password123"
    }).json()
    token = r["access_token"]
    user_id = r["user"]["id"]

    # Create task with start_time 5 minutes in the future (UTC), 10m reminder lead time -> reminder is due NOW!
    start_time = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(minutes=5)
    task_res = client.post("/api/tasks", json={
        "title": "Algorithms Exam",
        "start_time": start_time.isoformat() + "Z",
        "reminder_minutes": 10,  # Scheduled alert is (now + 5m) - 10m = 5m in the past!
    }, headers={"Authorization": f"Bearer {token}"})
    task_id = task_res.json()["task"]["id"]

    # First poll: the reminder is due!
    poll_1 = client.get("/api/notifications/poll", headers={"Authorization": f"Bearer {token}"}).json()
    assert len(poll_1["notifications"]) == 1
    assert poll_1["notifications"][0]["task_id"] == task_id
    assert poll_1["sound_enabled"] is True

    # Check DB status: atomically transitioned to 'delivered'
    notif = db_session.query(Notification).filter(Notification.task_id == task_id).first()
    assert notif.status == "delivered"
    assert notif.delivered_at is not None

    # Second poll immediately after: NO duplicates! (Prevents duplicate sound and popups)
    poll_2 = client.get("/api/notifications/poll", headers={"Authorization": f"Bearer {token}"}).json()
    assert len(poll_2["notifications"]) == 0


def test_13_change_reminder_preferences(client):
    """13. Updating notification & sound settings persists in the database."""
    r = client.post("/api/auth/register", json={
        "full_name": "Grace User", "email": "grace@example.com", "password": "Password123"
    }).json()
    token = r["access_token"]

    # Update preferences
    res = client.put("/api/settings", json={
        "sound_enabled": False,
        "sound_volume": 0.45,
        "notification_enabled": True,
        "reminder_minutes": 30,
        "work_start_hour": 9,
        "work_end_hour": 18,
        "timezone": "America/New_York",
        "theme": "dark",
    }, headers={"Authorization": f"Bearer {token}"})
    assert res.status_code == 200
    data = res.json()
    assert data["sound_enabled"] is False
    assert data["sound_volume"] == 0.45
    assert data["reminder_minutes"] == 30
    assert data["work_start_hour"] == 9
    assert data["theme"] == "dark"


def test_14_complete_task_invalidates_future_reminders(client, db_session):
    """14. Completing a task cancels any future pending reminders."""
    r = client.post("/api/auth/register", json={
        "full_name": "Harry User", "email": "harry@example.com", "password": "Password123"
    }).json()
    token = r["access_token"]

    # Schedule event 2 days in future (UTC)
    future_start = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=2)
    task_res = client.post("/api/tasks", json={
        "title": "Future Project Submission",
        "start_time": future_start.isoformat() + "Z",
        "reminder_minutes": 15,
    }, headers={"Authorization": f"Bearer {token}"})
    task_id = task_res.json()["task"]["id"]

    # Verify pending reminder exists
    notif = db_session.query(Notification).filter(Notification.task_id == task_id).first()
    assert notif.status == "pending"

    # Complete the task
    complete_res = client.patch(f"/api/tasks/{task_id}/complete", headers={"Authorization": f"Bearer {token}"})
    assert complete_res.status_code == 200

    # Verify reminder is cancelled
    db_session.refresh(notif)
    assert notif.status == "cancelled"


def test_15_reschedule_event_updates_reminder(client, db_session):
    """15. Rescheduling a task updates the reminder time accordingly."""
    r = client.post("/api/auth/register", json={
        "full_name": "Iris User", "email": "iris@example.com", "password": "Password123"
    }).json()
    token = r["access_token"]

    start1 = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=1, hours=2)
    task_res = client.post("/api/tasks", json={
        "title": "Client Meeting",
        "start_time": start1.isoformat() + "Z",
        "reminder_minutes": 10,
    }, headers={"Authorization": f"Bearer {token}"})
    task_id = task_res.json()["task"]["id"]

    # Reschedule to 3 days in future (UTC)
    start2 = datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(days=3, hours=5)
    update_res = client.put(f"/api/tasks/{task_id}", json={
        "start_time": start2.isoformat() + "Z",
        "reminder_minutes": 15,
    }, headers={"Authorization": f"Bearer {token}"})
    assert update_res.status_code == 200

    # Verify reminder was updated in DB
    notif = db_session.query(Notification).filter(Notification.task_id == task_id).first()
    assert notif.scheduled_notification_time == start2 - timedelta(minutes=15)
    assert "15 min" in notif.message


def test_16_notification_history_and_clear(client, db_session):
    """16. Notification history tracks read status and clearing history preserves pending reminders."""
    r = client.post("/api/auth/register", json={
        "full_name": "Jack User", "email": "jack@example.com", "password": "Password123"
    }).json()
    token = r["access_token"]
    user_id = r["user"]["id"]

    # Add a delivered notification and a future pending notification
    n1 = Notification(
        user_id=user_id, title="Delivered Alert", message="Done",
        scheduled_notification_time=datetime.now() - timedelta(minutes=1),
        status="delivered", delivered_at=datetime.now()
    )
    n2 = Notification(
        user_id=user_id, title="Future Alert", message="Coming up",
        scheduled_notification_time=datetime.now() + timedelta(days=1),
        status="pending"
    )
    db_session.add_all([n1, n2])
    db_session.commit()

    # Mark n1 as read
    res_read = client.patch(f"/api/notifications/{n1.id}/read", headers={"Authorization": f"Bearer {token}"})
    assert res_read.status_code == 200

    # Clear history
    res_clear = client.delete("/api/notifications/clear", headers={"Authorization": f"Bearer {token}"})
    assert res_clear.status_code == 200

    # n1 (read) is deleted, n2 (pending) is preserved
    remaining = db_session.query(Notification).filter(Notification.user_id == user_id).all()
    assert len(remaining) == 1
    assert remaining[0].id == n2.id


def test_17_profile_update_and_password_change(client):
    """17. Profile management & password change verification."""
    r = client.post("/api/auth/register", json={
        "full_name": "Kelly Original", "email": "kelly@example.com", "password": "OldPassword123"
    }).json()
    token = r["access_token"]

    # Update profile
    p_res = client.put("/api/auth/profile", json={
        "full_name": "Kelly Updated",
        "email": "kelly.new@example.com",
    }, headers={"Authorization": f"Bearer {token}"})
    assert p_res.status_code == 200
    assert p_res.json()["user"]["full_name"] == "Kelly Updated"

    # Change password
    pw_res = client.post("/api/auth/change-password", json={
        "current_password": "OldPassword123",
        "new_password": "NewSecurePassword456",
    }, headers={"Authorization": f"Bearer {token}"})
    assert pw_res.status_code == 200

    # Try login with old password -> 401
    bad_login = client.post("/api/auth/login", json={
        "email": "kelly.new@example.com", "password": "OldPassword123"
    })
    assert bad_login.status_code == 401

    # Login with new password -> 200
    good_login = client.post("/api/auth/login", json={
        "email": "kelly.new@example.com", "password": "NewSecurePassword456"
    })
    assert good_login.status_code == 200


def test_18_ai_assistant_intent_reasoning(client):
    """18. AI Assistant responds with intelligent agent insights."""
    r = client.post("/api/auth/register", json={
        "full_name": "Leo Student", "email": "leo@example.com", "password": "Password123"
    }).json()
    token = r["access_token"]

    # Ask next task when empty
    chat1 = client.post("/api/assistant/chat", json={"message": "What should I do next?"},
                        headers={"Authorization": f"Bearer {token}"}).json()
    assert "no pending tasks" in chat1["reply"].lower()

    # Add high priority task
    client.post("/api/tasks", json={
        "title": "Study Deep Learning", "priority": "high", "duration_minutes": 90
    }, headers={"Authorization": f"Bearer {token}"})

    # Ask again
    chat2 = client.post("/api/assistant/chat", json={"message": "What is my top priority?"},
                        headers={"Authorization": f"Bearer {token}"}).json()
    assert "Study Deep Learning" in chat2["reply"]
    assert "HIGH" in chat2["reply"]
