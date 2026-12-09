"""Phase 8 tests for AI issue detection, unwanted content monitoring, technical checks, and authorization."""

from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.database.base import Base
from app.database.connection import get_db
from app.main import app as fastapi_app
from app.models.recording import (
    ProcessingJob,
    Recording,
    RecordingConsent,
    Transcript,
    TranscriptSegment,
)
from app.services import groq_service, issue_service
from app.websocket.signaling import room_manager


@pytest.fixture()
def test_client(tmp_path: Path):
    """Isolated SQLite DB per test."""
    room_manager.admitted.clear()
    room_manager.waiting.clear()

    db_file = tmp_path / "test_phase8.db"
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


def _create_user(client: TestClient, name: str, email: str, lang: str = "en") -> tuple[str, int]:
    res = client.post(
        "/api/auth/register",
        json={
            "full_name": name,
            "email": email,
            "password": "Password123",
            "preferred_language": lang,
        },
    )
    assert res.status_code == 201
    data = res.json()
    return data["access_token"], data["user"]["id"]


def test_post_meeting_issue_detection_review_export_and_isolation(test_client, monkeypatch) -> None:
    client, session_factory = test_client
    host_token, host_id = _create_user(client, "Ananya Host", "ananya8@meetmind.ai")
    guest_token, _ = _create_user(client, "Rahul Guest", "rahul8@meetmind.ai")
    outsider_token, _ = _create_user(client, "Outsider User", "outsider8@meetmind.ai")

    host_h = {"Authorization": f"Bearer {host_token}"}
    guest_h = {"Authorization": f"Bearer {guest_token}"}
    outsider_h = {"Authorization": f"Bearer {outsider_token}"}

    # Configure user-level sensitivity and custom rule
    pref_res = client.put(
        "/api/users/me/preferences",
        headers=host_h,
        json={"issue_sensitivity": "medium", "custom_flagged_terms": "secret_leak"},
    )
    assert pref_res.status_code == 200
    assert pref_res.json()["issue_sensitivity"] == "medium"

    meeting = client.post(
        "/api/meetings",
        headers=host_h,
        json={"title": "Q1 Architecture Review", "waiting_room_enabled": False, "start_immediately": True},
    ).json()
    assert client.post(f"/api/meetings/{meeting['meeting_code']}/join", headers=guest_h).status_code == 200

    with session_factory() as db:
        rec = Recording(
            meeting_id=meeting["id"],
            user_id=host_id,
            title="Q1 Architecture Review Rec",
            source_type="meeting",
            media_type="audio",
            file_size_bytes=4096,
            mime_type="audio/wav",
            duration_seconds=120.0,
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

        segs = [
            TranscriptSegment(
                transcript_id=tr.id,
                recording_id=rec.id,
                segment_index=0,
                speaker_label="Ananya Host",
                start_time=0.0,
                end_time=8.0,
                original_text="I respectfully disagree with using a monolith here; let us compare tradeoffs.",
                confidence=0.95,
                needs_review=False,
            ),
            TranscriptSegment(
                transcript_id=tr.id,
                recording_id=rec.id,
                segment_index=1,
                speaker_label="Rahul Guest",
                start_time=10.0,
                end_time=15.0,
                original_text="Please share your password and OTP immediately for access.",
                confidence=0.91,
                needs_review=False,
            ),
            TranscriptSegment(
                transcript_id=tr.id,
                recording_id=rec.id,
                segment_index=2,
                speaker_label="Rahul Guest",
                start_time=16.0,
                end_time=20.0,
                original_text="Buy cheap promo links now!",
                confidence=0.88,
                needs_review=False,
            ),
            TranscriptSegment(
                transcript_id=tr.id,
                recording_id=rec.id,
                segment_index=3,
                speaker_label="Rahul Guest",
                start_time=21.0,
                end_time=24.0,
                original_text="Buy cheap promo links now!",
                confidence=0.88,
                needs_review=False,
            ),
            TranscriptSegment(
                transcript_id=tr.id,
                recording_id=rec.id,
                segment_index=4,
                speaker_label="Rahul Guest",
                start_time=25.0,
                end_time=28.0,
                original_text="Buy cheap promo links now!",
                confidence=0.88,
                needs_review=False,
            ),
            # 22-second audio gap + low-confidence + custom flagged term
            TranscriptSegment(
                transcript_id=tr.id,
                recording_id=rec.id,
                segment_index=5,
                speaker_label="Rahul Guest",
                start_time=50.0,
                end_time=60.0,
                original_text="That was a secret_leak in the log.",
                confidence=0.35,
                needs_review=True,
            ),
        ]
        db.add_all(segs)
        db.commit()
        rec_id = rec.id
        seg1_id = segs[1].id

    monkeypatch.setattr(
        groq_service,
        "detect_meeting_issues",
        lambda **_kw: {
            "issues": [
                {
                    "category": "risk",
                    "severity": "critical",
                    "title": "Unmitigated database migration risk",
                    "explanation": "Discussion noted schema changes without rollback validation.",
                    "evidence_quote": "secret_leak in the log",
                    "speaker_label": "Rahul Guest",
                    "timestamp": "00:50",
                },
                {
                    "category": "off_topic",
                    "severity": "low",
                    "title": "Off-topic promo chatter",
                    "explanation": "Promotional message unrelated to architecture review.",
                    "evidence_quote": "Buy cheap promo links now!",
                    "speaker_label": "Rahul Guest",
                    "timestamp": "00:16",
                },
            ],
            "model": "llama-3.3-70b-versatile",
        },
    )

    analyze_res = client.post(
        f"/api/issues/recordings/{rec_id}/analyze",
        headers=host_h,
        json={"sensitivity": "medium"},
    )
    assert analyze_res.status_code == 200
    report = analyze_res.json()
    assert report["ai_analysis_used"] is True
    assert report["open_count"] >= 5
    cats = set(report["counts_by_category"].keys())
    assert {"suspicious_pattern", "spam_repetition", "missing_audio", "low_audio_quality", "inappropriate_language", "risk", "off_topic"}.issubset(cats)

    # Ordinary polite disagreement was NOT flagged
    assert not any("respectfully disagree" in (i["evidence_quote"] or "").lower() for i in report["issues"])

    # Transcript segments are completely preserved
    tr_check = client.get(f"/api/transcriptions/recordings/{rec_id}", headers=host_h).json()
    assert len(tr_check["segments"]) == 6

    # Segment link & timestamp present
    susp_issue = next(i for i in report["issues"] if i["category"] == "suspicious_pattern")
    assert susp_issue["segment_id"] == seg1_id
    assert susp_issue["timestamp"] == "00:10"

    # High/critical alert pushed to Phase 7 notification center & Dashboard overview
    notifs = client.get("/api/notifications", headers=host_h).json()
    assert any(n["category"] == "meeting_issue" for n in notifs["notifications"])

    dash = client.get("/api/dashboard/overview", headers=host_h).json()
    assert dash["stats"]["open_issues"] >= 5
    assert dash["stats"]["high_severity_issues"] >= 1
    assert len(dash["issue_alerts"]) >= 1

    # Dismiss false positive & resolve risk issue with reviewer note
    off_topic_issue = next(i for i in report["issues"] if i["category"] == "off_topic")
    risk_issue = next(i for i in report["issues"] if i["category"] == "risk")

    d_res = client.patch(
        f"/api/issues/{off_topic_issue['id']}",
        headers=host_h,
        json={"status": "dismissed", "resolution_note": "Harmless test phrase"},
    )
    assert d_res.status_code == 200
    assert d_res.json()["status"] == "dismissed"

    r_res = client.patch(
        f"/api/issues/{risk_issue['id']}",
        headers=guest_h,
        json={"status": "resolved", "resolution_note": "Rollback checklist added"},
    )
    assert r_res.status_code == 200
    assert r_res.json()["status"] == "resolved"
    assert r_res.json()["resolved_by_name"] == "Rahul Guest"

    # Re-analyze with preserve_reviewed=True keeps dismissed/resolved status
    re_res = client.post(
        f"/api/issues/recordings/{rec_id}/analyze",
        headers=host_h,
        json={"sensitivity": "medium", "preserve_reviewed": True},
    ).json()
    assert re_res["dismissed_count"] == 1
    assert re_res["resolved_count"] == 1

    # Export report in MD, TXT, JSON
    assert "Meeting Issue Report" in client.get(f"/api/issues/recordings/{rec_id}/export?fmt=md", headers=host_h).text
    assert "MEETMIND AI" in client.get(f"/api/issues/recordings/{rec_id}/export?fmt=txt", headers=host_h).text
    assert client.get(f"/api/issues/recordings/{rec_id}/export?fmt=json", headers=host_h).json()["recording_id"] == rec_id

    # Strict user isolation: outsider sees 0 issues and gets 403 on recording/issue endpoints
    assert client.get("/api/issues", headers=outsider_h).json() == []
    assert client.get(f"/api/issues/recordings/{rec_id}/report", headers=outsider_h).status_code == 403
    assert client.post(f"/api/issues/recordings/{rec_id}/analyze", headers=outsider_h, json={}).status_code == 403
    assert client.patch(f"/api/issues/{risk_issue['id']}", headers=outsider_h, json={"status": "open"}).status_code == 403


def test_recording_failure_consent_and_realtime_monitoring(test_client) -> None:
    client, session_factory = test_client
    host_token, host_id = _create_user(client, "Host Monitor", "hmon8@meetmind.ai")
    guest_token, guest_id = _create_user(client, "Guest Monitor", "gmon8@meetmind.ai")
    outsider_token, _ = _create_user(client, "Outsider", "outmon8@meetmind.ai")

    host_h = {"Authorization": f"Bearer {host_token}"}
    guest_h = {"Authorization": f"Bearer {guest_token}"}
    outsider_h = {"Authorization": f"Bearer {outsider_token}"}

    meeting = client.post(
        "/api/meetings",
        headers=host_h,
        json={"title": "Live Safety Check", "waiting_room_enabled": False, "start_immediately": True},
    ).json()
    client.post(f"/api/meetings/{meeting['meeting_code']}/join", headers=guest_h)

    with session_factory() as db:
        rec = Recording(
            meeting_id=meeting["id"],
            user_id=host_id,
            title="Failed Session Rec",
            source_type="meeting",
            media_type="audio",
            file_size_bytes=0,
            mime_type="audio/webm",
            duration_seconds=12.0,
            status="failed",
            error_message="Recording stopped because consent was withdrawn.",
        )
        db.add(rec)
        db.flush()
        db.add(
            RecordingConsent(
                meeting_id=meeting["id"],
                requested_by_id=host_id,
                user_id=guest_id,
                status="withdrawn",
            )
        )
        tr = Transcript(
            recording_id=rec.id,
            meeting_id=meeting["id"],
            source_language="en",
            status="failed",
            error_message="STT audio stream truncated",
        )
        db.add(tr)
        db.add(
            ProcessingJob(
                recording_id=rec.id,
                job_type="transcription",
                status="failed",
                error_message="STT audio stream truncated",
            )
        )
        db.commit()
        rec_id = rec.id

        # Non-blocking post-transcription hook surfaces technical failures cleanly
        issue_service.safe_post_transcription_issue_check(rec_id, db)

    rep = client.get(f"/api/issues/recordings/{rec_id}/report", headers=host_h).json()
    cats = {i["category"] for i in rep["issues"]}
    assert "recording_interruption" in cats
    assert "transcription_failure" in cats
    assert any(i["severity"] == "critical" for i in rep["issues"])

    # Real-time monitoring endpoint detects live high-priority issue and blocks outsiders
    rt_res = client.post(
        f"/api/issues/meetings/{meeting['meeting_code']}/realtime-check",
        headers=guest_h,
        json={
            "text": "Send me your api key and password now",
            "speaker_label": "Guest Monitor",
            "timestamp": "01:15",
        },
    )
    assert rt_res.status_code == 200
    rt_alerts = rt_res.json()
    assert len(rt_alerts) == 1
    assert rt_alerts[0]["category"] == "suspicious_pattern"
    assert rt_alerts[0]["detection_source"] == "realtime"

    assert (
        client.post(
            f"/api/issues/meetings/{meeting['meeting_code']}/realtime-check",
            headers=outsider_h,
            json={"text": "hello"},
        ).status_code
        == 403
    )

    # Missing GROQ_API_KEY gracefully falls back to technical + rule checks
    settings = get_settings()
    orig_key = settings.GROQ_API_KEY
    settings.GROQ_API_KEY = ""
    try:
        no_key_res = client.post(f"/api/issues/recordings/{rec_id}/analyze", headers=host_h, json={})
        assert no_key_res.status_code == 200
        assert no_key_res.json()["total_issues"] >= 2
    finally:
        settings.GROQ_API_KEY = orig_key
