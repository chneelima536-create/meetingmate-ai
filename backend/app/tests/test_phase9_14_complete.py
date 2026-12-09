"""Tests for Decision records, short/detailed summary, follow-up agenda, Reminders, AuditLogs, Analytics, and Chat Moderation."""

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
from app.models.audit import AuditLog
from app.models.recording import Recording, Transcript, TranscriptSegment
from app.models.summary import Decision
from app.services import groq_service
from app.websocket.signaling import room_manager


@pytest.fixture()
def test_client(tmp_path: Path):
    """Isolated SQLite DB and clean WebSocket manager per test."""
    room_manager.admitted.clear()
    room_manager.waiting.clear()

    db_file = tmp_path / "test_complete.db"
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
    orig_smtp_host = settings.SMTP_HOST
    settings.UPLOAD_DIR = str(tmp_path / "uploads")
    settings.SMTP_HOST = ""
    (tmp_path / "uploads" / "recordings").mkdir(parents=True, exist_ok=True)

    fastapi_app.dependency_overrides[get_db] = override_get_db
    with TestClient(fastapi_app) as client:
        yield client, TestingSessionLocal

    fastapi_app.dependency_overrides.clear()
    settings.UPLOAD_DIR = orig_upload_dir
    settings.SMTP_HOST = orig_smtp_host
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


def test_short_detailed_summary_follow_up_agenda_and_decisions_table(
    test_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, session_factory = test_client
    token, user_id = _create_user(client, "Meera Nair", "meera@meetmind.ai")
    headers = {"Authorization": f"Bearer {token}"}

    # Create meeting and seed recording + transcript
    mtg = client.post(
        "/api/meetings",
        headers=headers,
        json={"title": "Architecture Review", "start_immediately": True},
    )
    assert mtg.status_code == 201
    meeting_id = mtg.json()["id"]
    meeting_code = mtg.json()["meeting_code"]

    with session_factory() as db:
        rec = Recording(
            meeting_id=meeting_id,
            user_id=user_id,
            title="Architecture Review Recording",
            source_type="meeting",
            media_type="audio",
            file_size_bytes=1024,
            mime_type="audio/wav",
            duration_seconds=180.0,
            status="completed",
        )
        db.add(rec)
        db.flush()
        tr = Transcript(
            recording_id=rec.id,
            meeting_id=meeting_id,
            source_language="en",
            detected_language="en",
            status="completed",
            progress_percent=100,
            total_chunks=1,
            completed_chunks=1,
        )
        db.add(tr)
        db.flush()
        db.add_all(
            [
                TranscriptSegment(
                    transcript_id=tr.id,
                    recording_id=rec.id,
                    segment_index=0,
                    speaker_label="Meera Nair",
                    start_time=0.0,
                    end_time=25.0,
                    original_text="We decided to migrate auth tokens to short-lived JWTs.",
                    confidence=0.95,
                ),
                TranscriptSegment(
                    transcript_id=tr.id,
                    recording_id=rec.id,
                    segment_index=1,
                    speaker_label="Arjun",
                    start_time=26.0,
                    end_time=46.0,
                    original_text="Next meeting we should review Redis caching.",
                    confidence=0.92,
                ),
            ]
        )
        db.commit()
        rec_id = rec.id

    def fake_analyze(**_kwargs):
        return {
            "short_summary": "Team agreed to adopt short-lived JWTs and review caching next week.",
            "detailed_summary": "During the Architecture Review, Meera Nair proposed short-lived JWTs and Arjun suggested reviewing Redis caching in the next session.",
            "executive_summary": "Team agreed to adopt short-lived JWTs and review caching next week.",
            "meeting_minutes": "# Minutes\n- Adopted short-lived JWTs.",
            "discussion_points": [
                {
                    "topic": "Authentication Security",
                    "details": "Move to short-lived JWT tokens.",
                    "speakers": ["Meera Nair"],
                    "timestamp": "00:00",
                }
            ],
            "decisions": [
                {
                    "decision": "Migrate auth tokens to short-lived JWTs",
                    "context": "Improve security posture",
                    "owner": "Meera Nair",
                    "timestamp": "00:00",
                }
            ],
            "unresolved_questions": ["Which Redis tier should be provisioned?"],
            "follow_up_agenda": ["Review Redis caching benchmarks"],
            "action_items": [],
            "model": "mock-groq",
        }

    monkeypatch.setattr(groq_service, "analyze_meeting_transcript", fake_analyze)

    gen = client.post(
        f"/api/summaries/recordings/{rec_id}/generate",
        headers=headers,
        json={"summary_format": "medium", "language": "en"},
    )
    assert gen.status_code == 200
    body = gen.json()
    assert body["short_summary"] == "Team agreed to adopt short-lived JWTs and review caching next week."
    assert "Architecture Review" in body["detailed_summary"]
    assert body["follow_up_agenda"] == ["Review Redis caching benchmarks"]
    assert len(body["decisions"]) == 1

    # Verify normalized Decision table row exists
    with session_factory() as db:
        dec_rows = db.query(Decision).filter(Decision.summary_id == body["id"]).all()
        assert len(dec_rows) == 1
        assert dec_rows[0].decision_text == "Migrate auth tokens to short-lived JWTs"

    # Update follow_up_agenda and decisions via PATCH
    upd = client.patch(
        f"/api/summaries/{body['id']}",
        headers=headers,
        json={
            "follow_up_agenda": ["Finalize Redis TTL policy", "Load test auth service"],
            "decisions": [
                {
                    "decision": "Adopt 15-minute JWT expiry",
                    "context": "Confirmed after security check",
                    "owner": "Meera Nair",
                    "timestamp": "00:10",
                }
            ],
        },
    )
    assert upd.status_code == 200
    assert upd.json()["follow_up_agenda"] == ["Finalize Redis TTL policy", "Load test auth service"]

    with session_factory() as db:
        dec_rows = db.query(Decision).filter(Decision.summary_id == body["id"]).all()
        assert len(dec_rows) == 1
        assert dec_rows[0].decision_text == "Adopt 15-minute JWT expiry"

    # Analytics endpoint reflects meeting duration & speaking time
    analytics = client.get(f"/api/meetings/{meeting_code}/analytics", headers=headers)
    assert analytics.status_code == 200
    a_data = analytics.json()
    assert a_data["admitted_participants"] == 1
    assert len(a_data["speaking_time"]) == 2
    assert a_data["unresolved_questions_count"] == 1


def test_reminders_crud_and_honest_delivery_confirmation(test_client) -> None:
    client, _ = test_client
    token, _ = _create_user(client, "Kiran", "kiran@meetmind.ai")
    headers = {"Authorization": f"Bearer {token}"}

    past_due = (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat()

    # In-app reminder should confirm delivered
    r_inapp = client.post(
        "/api/reminders",
        headers=headers,
        json={
            "title": "Send meeting notes",
            "remind_at": past_due,
            "channel": "in_app",
        },
    )
    assert r_inapp.status_code == 201
    inapp_id = r_inapp.json()["id"]

    # Email reminder when SMTP is unconfigured MUST NOT claim delivered
    r_email = client.post(
        "/api/reminders",
        headers=headers,
        json={
            "title": "Email executive report",
            "remind_at": past_due,
            "channel": "email",
        },
    )
    assert r_email.status_code == 201
    email_id = r_email.json()["id"]

    scan = client.post("/api/reminders/scan", headers=headers)
    assert scan.status_code == 200
    assert scan.json()["custom_reminders_triggered"] == 2
    assert scan.json()["emails_sent"] == 0

    all_rems = {r["id"]: r for r in client.get("/api/reminders", headers=headers).json()}
    assert all_rems[inapp_id]["status"] == "triggered"
    assert all_rems[inapp_id]["delivery_status"] == "delivered"

    assert all_rems[email_id]["status"] == "triggered"
    assert all_rems[email_id]["delivery_status"] == "failed"
    assert "SMTP" in (all_rems[email_id]["delivery_error"] or "")

    # Mark completed and delete
    patch_res = client.patch(
        f"/api/reminders/{inapp_id}",
        headers=headers,
        json={"status": "completed"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["status"] == "completed"

    del_res = client.delete(f"/api/reminders/{email_id}", headers=headers)
    assert del_res.status_code == 204


def test_audit_logs_and_ws_spam_moderation_and_connection_quality(test_client) -> None:
    client, session_factory = test_client
    token, user_id = _create_user(client, "Host User", "host@meetmind.ai")
    headers = {"Authorization": f"Bearer {token}"}

    mtg = client.post(
        "/api/meetings",
        headers=headers,
        json={"title": "Moderation & Quality Check", "start_immediately": True},
    )
    assert mtg.status_code == 201
    code = mtg.json()["meeting_code"]

    # Report degraded WebRTC connection quality
    cq = client.post(
        f"/api/meetings/{code}/connection-quality",
        headers=headers,
        json={"connection_state": "disconnected", "rtt_ms": 650, "packet_loss_percent": 8.0},
    )
    assert cq.status_code == 200
    assert cq.json()["recorded"] is True

    # Connect to WebSocket and send rapid duplicate spam messages
    with client.websocket_connect(f"/ws/meetings/{code}?token={token}") as ws:
        _ = ws.receive_json()  # room_state
        for _ in range(6):
            ws.send_json({"type": "chat_message", "content": "buy now spam"})
            msg = ws.receive_json()
            if msg["type"] == "error":
                assert "moderation" in msg["message"].lower()
                break

    analytics = client.get(f"/api/meetings/{code}/analytics", headers=headers).json()
    assert analytics["audio_quality_issues_count"] >= 1
    assert analytics["repeated_discussion_count"] >= 1

    # Audit logs recorded for register + meeting.create
    logs = client.get("/api/audit-logs", headers=headers).json()
    actions = {item["action"] for item in logs}
    assert "auth.register" in actions
    assert "meeting.create" in actions

    with session_factory() as db:
        assert db.query(AuditLog).filter(AuditLog.user_id == user_id).count() >= 2
