"""Phase 7 tests for smart reminders, task monitoring, history, transcript extraction, and notifications."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.database.base import Base
from app.database.connection import get_db
from app.main import app as fastapi_app
from app.models.recording import Recording, Transcript, TranscriptSegment
from app.services import email_service, groq_service
from app.websocket.signaling import room_manager


@pytest.fixture()
def test_client(tmp_path: Path):
    """Isolated SQLite DB per test."""
    room_manager.admitted.clear()
    room_manager.waiting.clear()

    db_file = tmp_path / "test_phase7.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(test_engine, "connect")
    def _enable_fk(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    settings = get_settings()
    orig_upload_dir = settings.UPLOAD_DIR
    settings.UPLOAD_DIR = str(tmp_path / "uploads")
    (tmp_path / "uploads" / "recordings").mkdir(parents=True, exist_ok=True)

    fastapi_app.dependency_overrides[get_db] = override_get_db
    with TestClient(fastapi_app) as client:
        yield client, TestingSessionLocal

    fastapi_app.dependency_overrides.clear()
    settings.UPLOAD_DIR = orig_upload_dir
    room_manager.admitted.clear()
    room_manager.waiting.clear()
    test_engine.dispose()


def _create_user(client: TestClient, name: str, email: str) -> tuple[str, int]:
    res = client.post(
        "/api/auth/register",
        json={
            "full_name": name,
            "email": email,
            "password": "Password123",
            "preferred_language": "en",
        },
    )
    assert res.status_code == 201
    data = res.json()
    return data["access_token"], data["user"]["id"]


def test_smart_reminders_dedup_preferences_and_notifications(test_client, monkeypatch) -> None:
    client, _ = test_client
    host_token, host_id = _create_user(client, "Host Lead", "lead7@meetmind.ai")
    dev_token, dev_id = _create_user(client, "Dev Member", "dev7@meetmind.ai")
    outsider_token, _ = _create_user(client, "Outsider", "out7@meetmind.ai")

    host_h = {"Authorization": f"Bearer {host_token}"}
    dev_h = {"Authorization": f"Bearer {dev_token}"}
    outsider_h = {"Authorization": f"Bearer {outsider_token}"}

    meeting = client.post(
        "/api/meetings",
        headers=host_h,
        json={"title": "Phase 7 Standup", "waiting_room_enabled": False, "start_immediately": True},
    ).json()
    assert client.post(f"/api/meetings/{meeting['meeting_code']}/join", headers=dev_h).status_code == 200

    # Configure dev reminder lead time to 48h
    pref_res = client.put(
        "/api/users/me/preferences",
        headers=dev_h,
        json={"reminder_lead_hours": 48, "email_notifications": True, "reminder_notifications": True},
    )
    assert pref_res.status_code == 200
    assert pref_res.json()["reminder_lead_hours"] == 48

    upcoming_due = (datetime.now(timezone.utc) + timedelta(hours=12)).isoformat()
    overdue_due = (datetime.now(timezone.utc) - timedelta(hours=6)).isoformat()

    # Creating tasks assigned to dev creates assignment notifications
    t_upcoming = client.post(
        "/api/tasks",
        headers=host_h,
        json={
            "title": "Submit API spec",
            "meeting_id": meeting["id"],
            "assignee_user_id": dev_id,
            "priority": "high",
            "due_date": upcoming_due,
        },
    ).json()
    t_overdue = client.post(
        "/api/tasks",
        headers=host_h,
        json={
            "title": "Renew staging cert",
            "meeting_id": meeting["id"],
            "assignee_user_id": dev_id,
            "priority": "medium",
            "due_date": overdue_due,
        },
    ).json()

    sent_emails: list[tuple[str, str]] = []
    monkeypatch.setattr(
        email_service,
        "send_email_notification",
        lambda to_email, subject, body: sent_emails.append((to_email, subject)) or True,
    )

    # First reminder scan sends 1 upcoming + 1 overdue + 2 emails
    scan1 = client.post("/api/notifications/run-reminder-check", headers=dev_h)
    assert scan1.status_code == 200
    assert scan1.json()["upcoming_sent"] == 1
    assert scan1.json()["overdue_sent"] == 1
    assert scan1.json()["emails_sent"] == 2
    assert len(sent_emails) == 2

    # Second immediate scan sends ZERO duplicates
    scan2 = client.post("/api/notifications/run-reminder-check", headers=dev_h)
    assert scan2.status_code == 200
    assert scan2.json()["upcoming_sent"] == 0
    assert scan2.json()["overdue_sent"] == 0

    # Notification center lists assignment + upcoming + overdue notifications
    notifs = client.get("/api/notifications", headers=dev_h).json()
    assert notifs["unread_count"] == 4
    first_id = notifs["notifications"][0]["id"]

    # Outsider cannot mark dev's notification read
    assert client.post(f"/api/notifications/{first_id}/read", headers=outsider_h).status_code == 403
    assert client.post(f"/api/notifications/{first_id}/read", headers=dev_h).status_code == 200
    assert client.get("/api/notifications", headers=dev_h).json()["unread_count"] == 3

    assert client.post("/api/notifications/read-all", headers=dev_h).json()["marked_read"] == 3
    assert client.get("/api/notifications", headers=dev_h).json()["unread_count"] == 0

    # Complete task & verify activity history + stats + completion notification to owner
    assert (
        client.patch(
            f"/api/tasks/{t_upcoming['id']}",
            headers=dev_h,
            json={"status": "completed", "note": "Verified on staging"},
        ).status_code
        == 200
    )
    history = client.get(f"/api/tasks/{t_upcoming['id']}/history", headers=host_h).json()
    assert any(h["event_type"] == "created" for h in history)
    assert any(h["event_type"] == "status_changed" and h["new_value"] == "completed" for h in history)
    assert any(h["event_type"] == "note_added" and h["note"] == "Verified on staging" for h in history)

    host_notifs = client.get("/api/notifications", headers=host_h).json()
    assert any(n["category"] == "task_completed" for n in host_notifs["notifications"])

    # Disabling reminder_notifications suppresses new reminders
    assert (
        client.put(
            "/api/users/me/preferences",
            headers=dev_h,
            json={"reminder_notifications": False},
        ).status_code
        == 200
    )
    t_soon = client.post(
        "/api/tasks",
        headers=host_h,
        json={
            "title": "Suppressed reminder task",
            "meeting_id": meeting["id"],
            "assignee_user_id": dev_id,
            "priority": "low",
            "due_date": (datetime.now(timezone.utc) + timedelta(hours=3)).isoformat(),
        },
    ).json()
    assert t_soon["id"] > 0
    suppressed_scan = client.post("/api/notifications/run-reminder-check", headers=dev_h).json()
    assert suppressed_scan["upcoming_sent"] == 0

    stats = client.get("/api/tasks/stats?scope=team", headers=host_h).json()
    assert stats["total"] == 3
    assert stats["completed"] == 1
    assert stats["overdue"] == 1
    assert stats["completion_rate"] == 33.3

    dash = client.get("/api/dashboard/overview", headers=host_h).json()
    assert dash["stats"]["overdue_tasks"] == 1
    assert dash["stats"]["task_completion_rate"] == 33.3
    assert dash["stats"]["unread_notifications"] >= 1


def test_extract_tasks_directly_from_transcript(test_client, monkeypatch) -> None:
    client, session_factory = test_client
    host_token, host_id = _create_user(client, "Ananya Host", "ananya7@meetmind.ai")
    guest_token, guest_id = _create_user(client, "Rahul Dev", "rahul7@meetmind.ai")
    host_h = {"Authorization": f"Bearer {host_token}"}
    guest_h = {"Authorization": f"Bearer {guest_token}"}

    meeting = client.post(
        "/api/meetings",
        headers=host_h,
        json={"title": "Sprint Sync", "waiting_room_enabled": False, "start_immediately": True},
    ).json()
    client.post(f"/api/meetings/{meeting['meeting_code']}/join", headers=guest_h)

    with session_factory() as db:
        rec = Recording(
            meeting_id=meeting["id"],
            user_id=host_id,
            title="Sprint Sync Rec",
            source_type="meeting",
            media_type="audio",
            file_size_bytes=512,
            mime_type="audio/wav",
            status="completed",
        )
        db.add(rec)
        db.flush()
        tr = Transcript(
            recording_id=rec.id,
            meeting_id=meeting["id"],
            source_language="en",
            detected_language="en",
            status="completed",
            progress_percent=100,
        )
        db.add(tr)
        db.flush()
        db.add(
            TranscriptSegment(
                transcript_id=tr.id,
                recording_id=rec.id,
                segment_index=0,
                speaker_label="Rahul Dev",
                start_time=5.0,
                end_time=15.0,
                original_text="I will deploy the payment webhook fix by tomorrow.",
            )
        )
        db.commit()
        rec_id = rec.id

    monkeypatch.setattr(
        groq_service,
        "extract_tasks_from_transcript",
        lambda **_kw: {
            "action_items": [
                {
                    "title": "Deploy payment webhook fix",
                    "description": "Push hotfix to production",
                    "assignee_name": "Rahul Dev",
                    "due_date": (datetime.now(timezone.utc) + timedelta(days=1)).date().isoformat(),
                    "priority": "high",
                    "source_quote": "I will deploy the payment webhook fix by tomorrow.",
                    "source_timestamp": "00:05",
                },
                {
                    "title": "Audit legacy API endpoints",
                    "description": "Unassigned follow-up task",
                    "assignee_name": None,
                    "due_date": None,
                    "priority": "low",
                    "source_quote": None,
                    "source_timestamp": None,
                },
            ],
            "model": "llama-3.3-70b-versatile",
        },
    )

    res = client.post(f"/api/tasks/extract/recordings/{rec_id}", headers=host_h)
    assert res.status_code == 200
    items = res.json()
    assert len(items) == 2
    assert items[0]["assignee_user_id"] == guest_id
    assert items[0]["priority"] == "high"
    # Unassigned task keeps assignee_name/assignee_user_id/due_date as None
    assert items[1]["assignee_user_id"] is None
    assert items[1]["assignee_name"] is None
    assert items[1]["due_date"] is None

    # Individual scope for guest shows their extracted task
    mine = client.get("/api/tasks?scope=mine", headers=guest_h).json()
    assert len(mine) == 1
    assert mine[0]["title"] == "Deploy payment webhook fix"

    # Generating summary creates meeting_followup notification for admitted guest
    monkeypatch.setattr(
        groq_service,
        "analyze_meeting_transcript",
        lambda **_kw: {
            "executive_summary": "Sprint sync summary.",
            "meeting_minutes": "Minutes.",
            "discussion_points": [],
            "decisions": [],
            "unresolved_questions": [],
            "action_items": [],
            "model": "llama-3.3-70b-versatile",
        },
    )
    assert client.post(f"/api/summaries/recordings/{rec_id}/generate", headers=host_h, json={}).status_code == 200
    guest_notifs = client.get("/api/notifications", headers=guest_h).json()
    assert any(n["category"] == "meeting_followup" for n in guest_notifs["notifications"])


def test_extract_tasks_handles_missing_groq_key_gracefully(test_client, monkeypatch) -> None:
    client, session_factory = test_client
    token, user_id = _create_user(client, "No Key User", "nokey7@meetmind.ai")
    headers = {"Authorization": f"Bearer {token}"}

    with session_factory() as db:
        rec = Recording(
            user_id=user_id,
            title="Offline Recording",
            source_type="upload",
            media_type="audio",
            file_size_bytes=256,
            mime_type="audio/wav",
            status="completed",
        )
        db.add(rec)
        db.flush()
        tr = Transcript(
            recording_id=rec.id,
            source_language="en",
            status="completed",
            progress_percent=100,
        )
        db.add(tr)
        db.flush()
        db.add(
            TranscriptSegment(
                transcript_id=tr.id,
                recording_id=rec.id,
                segment_index=0,
                speaker_label="Speaker 1",
                start_time=0.0,
                end_time=5.0,
                original_text="Let's prepare the Q1 deck.",
            )
        )
        db.commit()
        rec_id = rec.id

    settings = get_settings()
    orig_key = settings.GROQ_API_KEY
    settings.GROQ_API_KEY = ""
    try:
        res = client.post(f"/api/tasks/extract/recordings/{rec_id}", headers=headers)
        assert res.status_code == 400
        assert "groq_api_key" in res.json()["detail"].lower()
    finally:
        settings.GROQ_API_KEY = orig_key
