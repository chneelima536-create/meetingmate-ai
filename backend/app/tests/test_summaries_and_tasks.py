"""Phase 5 tests for AI meeting summaries, minutes, decisions, action items, and dashboard."""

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
from app.services import groq_service
from app.websocket.signaling import room_manager


@pytest.fixture()
def test_client(tmp_path: Path):
    """Isolated SQLite DB, upload dir, and clean WebSocket manager per test."""
    room_manager.admitted.clear()
    room_manager.waiting.clear()

    db_file = tmp_path / "test_phase5.db"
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


def _seed_completed_transcript(
    session_factory,
    owner_id: int,
    meeting_id: int | None = None,
    title: str = "Q4 Launch Sync",
) -> int:
    with session_factory() as db:
        rec = Recording(
            meeting_id=meeting_id,
            user_id=owner_id,
            title=title,
            source_type="meeting" if meeting_id else "upload",
            media_type="audio",
            file_size_bytes=2048,
            mime_type="audio/wav",
            duration_seconds=125.0,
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
            model_name="whisper-large-v3-turbo",
        )
        db.add(tr)
        db.flush()

        db.add_all(
            [
                TranscriptSegment(
                    transcript_id=tr.id,
                    recording_id=rec.id,
                    segment_index=0,
                    speaker_label="Ananya Rao",
                    start_time=0.0,
                    end_time=12.0,
                    original_text="Let's finalize the Q4 API release schedule today.",
                    confidence=0.96,
                    needs_review=False,
                ),
                TranscriptSegment(
                    transcript_id=tr.id,
                    recording_id=rec.id,
                    segment_index=1,
                    speaker_label="Rahul Sharma",
                    start_time=14.0,
                    end_time=28.0,
                    original_text="We decided to ship v2 on Friday. I will publish the migration guide by Thursday.",
                    confidence=0.94,
                    needs_review=False,
                ),
            ]
        )
        db.commit()
        return rec.id


def test_generate_summary_minutes_decisions_and_tasks(test_client, monkeypatch) -> None:
    client, session_factory = test_client
    host_token, host_id = _create_user(client, "Ananya Rao", "ananya@meetmind.ai")
    guest_token, guest_id = _create_user(client, "Rahul Sharma", "rahul@meetmind.ai")
    outsider_token, _ = _create_user(client, "Outsider User", "outsider@meetmind.ai")

    host_h = {"Authorization": f"Bearer {host_token}"}
    guest_h = {"Authorization": f"Bearer {guest_token}"}
    outsider_h = {"Authorization": f"Bearer {outsider_token}"}

    meeting = client.post(
        "/api/meetings",
        headers=host_h,
        json={"title": "Q4 Launch Sync", "waiting_room_enabled": False, "start_immediately": True},
    ).json()
    assert client.post(f"/api/meetings/{meeting['meeting_code']}/join", headers=guest_h).status_code == 200

    rec_id = _seed_completed_transcript(session_factory, host_id, meeting["id"], "Q4 Launch Sync")

    yesterday = (datetime.now(timezone.utc) - timedelta(days=1)).date().isoformat()
    next_week = (datetime.now(timezone.utc) + timedelta(days=7)).date().isoformat()

    captured_kwargs = {}

    def fake_analyze(**kwargs):
        captured_kwargs.update(kwargs)
        return {
            "executive_summary": "The team aligned on shipping the Q4 v2 API on Friday with migration docs due beforehand.",
            "meeting_minutes": "# Overview\nDiscussed Q4 API release.\n\n# Decisions\nShip v2 on Friday.",
            "discussion_points": [
                {
                    "topic": "Q4 API Release Schedule",
                    "details": "Reviewed readiness and release date options for v2.",
                    "speakers": ["Ananya Rao", "Rahul Sharma"],
                    "timestamp": "00:00",
                }
            ],
            "decisions": [
                {
                    "decision": "Ship v2 API on Friday",
                    "context": "All core endpoints passed integration checks.",
                    "owner": "Rahul Sharma",
                    "timestamp": "00:14",
                }
            ],
            "unresolved_questions": ["Should we notify enterprise beta customers 24h earlier?"],
            "action_items": [
                {
                    "title": "Publish v2 migration guide",
                    "description": "Write upgrade notes for breaking schema changes.",
                    "assignee_name": "Rahul Sharma",
                    "due_date": next_week,
                    "priority": "high",
                    "source_quote": "I will publish the migration guide by Thursday.",
                    "source_timestamp": "00:14",
                },
                {
                    "title": "Verify staging SSL certificates",
                    "description": "Overdue pre-launch checklist item.",
                    "assignee_name": "Ananya Rao",
                    "due_date": yesterday,
                    "priority": "medium",
                    "source_quote": None,
                    "source_timestamp": None,
                },
            ],
            "model": "llama-3.3-70b-versatile",
        }

    monkeypatch.setattr(groq_service, "analyze_meeting_transcript", fake_analyze)

    gen_res = client.post(
        f"/api/summaries/recordings/{rec_id}/generate",
        headers=host_h,
        json={"summary_format": "detailed", "language": "en"},
    )
    assert gen_res.status_code == 200
    summary = gen_res.json()
    assert summary["summary_format"] == "detailed"
    assert summary["language"] == "en"
    assert "Ananya Rao" in summary["participants"]
    assert "Rahul Sharma" in summary["participants"]
    assert len(summary["discussion_points"]) == 1
    assert len(summary["decisions"]) == 1
    assert len(summary["unresolved_questions"]) == 1
    assert len(summary["action_items"]) == 2
    assert captured_kwargs["summary_format"] == "detailed"

    # Assignee auto-matching & overdue check
    rahul_task = next(t for t in summary["action_items"] if t["title"] == "Publish v2 migration guide")
    assert rahul_task["assignee_user_id"] == guest_id
    assert rahul_task["is_overdue"] is False
    assert rahul_task["is_ai_generated"] is True
    assert rahul_task["is_confirmed"] is False

    ananya_task = next(t for t in summary["action_items"] if t["title"] == "Verify staging SSL certificates")
    assert ananya_task["assignee_user_id"] == host_id
    assert ananya_task["is_overdue"] is True

    # Guest (admitted participant) can view summary & export
    assert client.get(f"/api/summaries/recording/{rec_id}", headers=guest_h).status_code == 200
    exp_md = client.get(f"/api/summaries/{summary['id']}/export?fmt=md", headers=guest_h)
    assert exp_md.status_code == 200
    assert "Ship v2 API on Friday" in exp_md.text

    exp_txt = client.get(f"/api/summaries/{summary['id']}/export?fmt=txt", headers=guest_h)
    assert exp_txt.status_code == 200
    assert "EXECUTIVE SUMMARY" in exp_txt.text

    exp_json = client.get(f"/api/summaries/{summary['id']}/export?fmt=json", headers=guest_h)
    assert exp_json.status_code == 200
    assert exp_json.json()["id"] == summary["id"]

    # Outsider is strictly forbidden
    assert client.get(f"/api/summaries/{summary['id']}", headers=outsider_h).status_code == 403
    assert client.get("/api/summaries", headers=outsider_h).json() == []
    assert client.get("/api/tasks", headers=outsider_h).json() == []


def test_edit_translate_and_regenerate_preserves_confirmed_tasks(test_client, monkeypatch) -> None:
    client, session_factory = test_client
    token, user_id = _create_user(client, "Priya Nair", "priya@meetmind.ai")
    headers = {"Authorization": f"Bearer {token}"}
    rec_id = _seed_completed_transcript(session_factory, user_id, None, "Design Review")

    call_count = {"n": 0}

    def fake_analyze(**_kwargs):
        call_count["n"] += 1
        return {
            "executive_summary": f"Summary pass {call_count['n']}",
            "meeting_minutes": f"Minutes pass {call_count['n']}",
            "discussion_points": [{"topic": "UI", "details": "Reviewed dark mode.", "speakers": ["Priya"], "timestamp": "00:05"}],
            "decisions": [{"decision": "Adopt dark slate palette", "context": None, "owner": "Priya", "timestamp": "00:10"}],
            "unresolved_questions": [],
            "action_items": [
                {
                    "title": f"AI Task Pass {call_count['n']}",
                    "description": "Update Figma tokens",
                    "assignee_name": "Priya Nair",
                    "due_date": None,
                    "priority": "medium",
                    "source_quote": None,
                    "source_timestamp": None,
                }
            ],
            "model": "llama-3.3-70b-versatile",
        }

    monkeypatch.setattr(groq_service, "analyze_meeting_transcript", fake_analyze)

    s1 = client.post(f"/api/summaries/recordings/{rec_id}/generate", headers=headers, json={}).json()
    task1_id = s1["action_items"][0]["id"]

    # Confirm task 1 so regeneration preserves it
    conf = client.post(f"/api/tasks/{task1_id}/confirm", headers=headers)
    assert conf.status_code == 200
    assert conf.json()["is_confirmed"] is True

    # Edit summary
    patched = client.patch(
        f"/api/summaries/{s1['id']}",
        headers=headers,
        json={"executive_summary": "Edited executive summary"},
    )
    assert patched.status_code == 200
    assert patched.json()["executive_summary"] == "Edited executive summary"

    # Translate summary
    monkeypatch.setattr(
        groq_service,
        "translate_meeting_summary_payload",
        lambda **_kw: {
            "executive_summary": "సవరించిన సారాంశం",
            "meeting_minutes": "మినిట్స్",
            "discussion_points": [{"topic": "UI", "details": "డార్క్ మోడ్", "speakers": ["Priya"], "timestamp": "00:05"}],
            "decisions": [{"decision": "డార్క్ స్లేట్", "context": None, "owner": "Priya", "timestamp": "00:10"}],
            "unresolved_questions": [],
            "action_items": [{"id": task1_id, "title": "డిజైన్ టోకెన్స్", "description": "అప్డేట్"}],
        },
    )
    tr_res = client.post(
        f"/api/summaries/{s1['id']}/translate",
        headers=headers,
        json={"target_language": "te"},
    )
    assert tr_res.status_code == 200
    assert tr_res.json()["language"] == "te"
    assert tr_res.json()["executive_summary"] == "సవరించిన సారాంశం"

    # Regenerate summary: confirmed task stays, new AI task is added
    s2 = client.post(
        f"/api/summaries/recordings/{rec_id}/generate",
        headers=headers,
        json={"summary_format": "short", "replace_unconfirmed_tasks": True},
    ).json()
    assert s2["summary_format"] == "short"
    titles = {t["title"] for t in s2["action_items"]}
    assert "డిజైన్ టోకెన్స్" in titles
    assert "AI Task Pass 2" in titles

    # Delete summary
    del_res = client.delete(f"/api/summaries/{s2['id']}", headers=headers)
    assert del_res.status_code == 204
    assert client.get(f"/api/summaries/{s2['id']}", headers=headers).status_code == 404


def test_tasks_crud_filtering_deadlines_and_dashboard(test_client, monkeypatch) -> None:
    client, session_factory = test_client
    host_token, host_id = _create_user(client, "Host Lead", "lead@meetmind.ai")
    dev_token, dev_id = _create_user(client, "Dev Member", "dev@meetmind.ai")
    host_h = {"Authorization": f"Bearer {host_token}"}
    dev_h = {"Authorization": f"Bearer {dev_token}"}

    meeting = client.post(
        "/api/meetings",
        headers=host_h,
        json={"title": "Sprint Planning", "waiting_room_enabled": False, "start_immediately": True},
    ).json()
    assert client.post(f"/api/meetings/{meeting['meeting_code']}/join", headers=dev_h).status_code == 200

    # Assignable users should include both host and dev
    assignees = client.get(f"/api/tasks/assignees?meeting_id={meeting['id']}", headers=host_h).json()
    assert {u["id"] for u in assignees} == {host_id, dev_id}

    past_due = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
    future_due = (datetime.now(timezone.utc) + timedelta(days=3)).isoformat()

    t1 = client.post(
        "/api/tasks",
        headers=host_h,
        json={
            "title": "Fix OAuth callback",
            "meeting_id": meeting["id"],
            "assignee_user_id": dev_id,
            "priority": "high",
            "due_date": past_due,
        },
    ).json()
    assert t1["is_overdue"] is True
    assert t1["assignee_name"] == "Dev Member"

    t2 = client.post(
        "/api/tasks",
        headers=host_h,
        json={
            "title": "Prepare sprint demo",
            "meeting_id": meeting["id"],
            "assignee_user_id": host_id,
            "priority": "low",
            "due_date": future_due,
        },
    ).json()
    assert t2["is_overdue"] is False

    # Filtering tests
    assert len(client.get("/api/tasks?overdue_only=true", headers=host_h).json()) == 1
    assert len(client.get("/api/tasks?priority=high", headers=host_h).json()) == 1
    assert len(client.get("/api/tasks?assigned_to_me=true", headers=dev_h).json()) == 1
    assert len(client.get("/api/tasks?search=OAuth", headers=host_h).json()) == 1

    # Complete task 1 as assigned dev
    done = client.patch(
        f"/api/tasks/{t1['id']}",
        headers=dev_h,
        json={"status": "completed"},
    ).json()
    assert done["status"] == "completed"
    assert done["is_overdue"] is False
    assert done["completed_at"] is not None

    # Clear due_date on task 2
    cleared = client.patch(
        f"/api/tasks/{t2['id']}",
        headers=host_h,
        json={"due_date": None},
    ).json()
    assert cleared["due_date"] is None

    # Re-add due date for dashboard upcoming_reminders verification
    client.patch(f"/api/tasks/{t2['id']}", headers=host_h, json={"due_date": future_due})

    # Also generate 1 summary so dashboard reflects both summaries & tasks
    rec_id = _seed_completed_transcript(session_factory, host_id, meeting["id"], "Sprint Planning")
    monkeypatch.setattr(
        groq_service,
        "analyze_meeting_transcript",
        lambda **_kw: {
            "executive_summary": "Sprint goals finalized.",
            "meeting_minutes": "Sprint minutes.",
            "discussion_points": [],
            "decisions": [],
            "unresolved_questions": [],
            "action_items": [],
            "model": "llama-3.3-70b-versatile",
        },
    )
    client.post(f"/api/summaries/recordings/{rec_id}/generate", headers=host_h, json={})

    dash = client.get("/api/dashboard/overview", headers=host_h).json()
    assert dash["stats"]["pending_tasks"] == 1
    assert dash["stats"]["completed_tasks"] == 1
    assert dash["stats"]["upcoming_reminders"] == 1
    assert dash["stats"]["total_summaries"] == 1
    assert len(dash["recent_summaries"]) == 1
    assert len(dash["upcoming_reminders"]) == 1
    assert dash["phase_info"]["current_phase"] == 5
    assert sum(d["tasks_completed"] for d in dash["activity_series"]) == 1

    # Delete task 2
    assert client.delete(f"/api/tasks/{t2['id']}", headers=host_h).status_code == 204


def test_generate_summary_requires_completed_transcript(test_client) -> None:
    client, session_factory = test_client
    token, user_id = _create_user(client, "No Transcript", "notr@meetmind.ai")
    headers = {"Authorization": f"Bearer {token}"}

    with session_factory() as db:
        rec = Recording(
            user_id=user_id,
            title="Raw Upload",
            source_type="upload",
            media_type="audio",
            file_size_bytes=512,
            mime_type="audio/wav",
            status="ready",
        )
        db.add(rec)
        db.commit()
        db.refresh(rec)
        rec_id = rec.id

    res = client.post(f"/api/summaries/recordings/{rec_id}/generate", headers=headers, json={})
    assert res.status_code == 400
    assert "transcription" in res.json()["detail"].lower()
