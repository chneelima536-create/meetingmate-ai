"""Phase 6 tests for vector indexing, privacy-scoped semantic search, and RAG chatbot."""

import math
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
from app.services import embedding_service, groq_service, vector_store
from app.websocket.signaling import room_manager


def _deterministic_embed(text: str) -> list[float]:
    """Produce a deterministic 16-dim L2-normalized semantic vector for offline HNSW tests."""
    buckets = [
        ("release", "launch", "friday", "v2", "ship", "api"),
        ("migration", "guide", "docs", "thursday", "schema", "upgrade"),
        ("budget", "cost", "pricing", "finance", "invoice", "quarter"),
        ("security", "oauth", "ssl", "auth", "token", "certificate"),
        ("design", "ui", "dark", "palette", "figma", "theme"),
        ("decision", "decided", "approved", "agreed", "finalized"),
        ("action", "task", "deadline", "assigned", "pending", "due"),
        ("database", "sqlite", "chroma", "vector", "search", "rag"),
    ]
    low = (text or "").lower()
    vec = [0.0] * 16
    for idx, keywords in enumerate(buckets):
        score = sum(low.count(kw) for kw in keywords)
        vec[idx] = float(score)
    # Character bigram hash into remaining 8 dimensions for general similarity
    for i in range(max(0, len(low) - 1)):
        bg = low[i : i + 2]
        slot = 8 + (sum(ord(ch) for ch in bg) % 8)
        vec[slot] += 0.15
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


@pytest.fixture()
def test_client(tmp_path: Path, monkeypatch):
    """Isolated SQLite DB, isolated vector store path, and deterministic embeddings."""
    room_manager.admitted.clear()
    room_manager.waiting.clear()
    vector_store.clear_vector_store_cache()

    db_file = tmp_path / "test_phase6.db"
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
    orig_chroma_path = settings.CHROMA_DB_PATH
    orig_backend = settings.VECTOR_DB_BACKEND
    settings.UPLOAD_DIR = str(tmp_path / "uploads")
    settings.CHROMA_DB_PATH = str(tmp_path / "vector_db")
    settings.VECTOR_DB_BACKEND = "auto"
    (tmp_path / "uploads" / "recordings").mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(
        embedding_service,
        "embed_texts",
        lambda texts: [_deterministic_embed(t) for t in texts],
    )
    monkeypatch.setattr(
        embedding_service,
        "embed_query",
        lambda text: _deterministic_embed(text),
    )

    fastapi_app.dependency_overrides[get_db] = override_get_db
    with TestClient(fastapi_app) as client:
        yield client, TestingSessionLocal

    fastapi_app.dependency_overrides.clear()
    vector_store.clear_vector_store_cache()
    settings.UPLOAD_DIR = orig_upload_dir
    settings.CHROMA_DB_PATH = orig_chroma_path
    settings.VECTOR_DB_BACKEND = orig_backend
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


def _seed_meeting_with_summary(
    client: TestClient,
    session_factory,
    monkeypatch,
    host_token: str,
    host_id: int,
    guest_token: str | None = None,
    title: str = "Q4 API Launch Sync",
) -> tuple[dict, int, int]:
    host_h = {"Authorization": f"Bearer {host_token}"}
    meeting = client.post(
        "/api/meetings",
        headers=host_h,
        json={"title": title, "waiting_room_enabled": False, "start_immediately": True},
    ).json()

    if guest_token:
        guest_h = {"Authorization": f"Bearer {guest_token}"}
        assert client.post(f"/api/meetings/{meeting['meeting_code']}/join", headers=guest_h).status_code == 200

    with session_factory() as db:
        rec = Recording(
            meeting_id=meeting["id"],
            user_id=host_id,
            title=f"{title} Recording",
            source_type="meeting",
            media_type="audio",
            file_size_bytes=1024,
            mime_type="audio/wav",
            duration_seconds=90.0,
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
                    end_time=15.0,
                    original_text="We decided to ship the v2 API release on Friday.",
                    confidence=0.95,
                    needs_review=False,
                ),
                TranscriptSegment(
                    transcript_id=tr.id,
                    recording_id=rec.id,
                    segment_index=1,
                    speaker_label="Rahul Sharma",
                    start_time=16.0,
                    end_time=30.0,
                    original_text="I will publish the migration guide and upgrade docs by Thursday.",
                    confidence=0.92,
                    needs_review=False,
                ),
            ]
        )
        db.commit()
        rec_id = rec.id

    monkeypatch.setattr(
        groq_service,
        "analyze_meeting_transcript",
        lambda **_kw: {
            "executive_summary": "Team agreed to ship the v2 API release on Friday with migration guide ready Thursday.",
            "meeting_minutes": "# Overview\nReviewed Q4 API launch.\n\n# Decisions\nShip v2 API on Friday.",
            "discussion_points": [
                {
                    "topic": "API Release Timeline",
                    "details": "Confirmed Friday release window and Thursday migration docs.",
                    "speakers": ["Ananya Rao", "Rahul Sharma"],
                    "timestamp": "00:00",
                }
            ],
            "decisions": [
                {
                    "decision": "Ship v2 API release on Friday",
                    "context": "Integration tests are green.",
                    "owner": "Ananya Rao",
                    "timestamp": "00:00",
                }
            ],
            "unresolved_questions": ["Confirm enterprise notification timing."],
            "action_items": [
                {
                    "title": "Publish migration guide",
                    "description": "Write v2 upgrade docs before release.",
                    "assignee_name": "Rahul Sharma",
                    "due_date": None,
                    "priority": "high",
                    "source_quote": "I will publish the migration guide and upgrade docs by Thursday.",
                    "source_timestamp": "00:16",
                }
            ],
            "model": "llama-3.3-70b-versatile",
        },
    )
    sum_res = client.post(
        f"/api/summaries/recordings/{rec_id}/generate",
        headers=host_h,
        json={"summary_format": "medium", "language": "en"},
    )
    assert sum_res.status_code == 200
    summary = sum_res.json()
    return meeting, rec_id, summary["id"]


def test_rag_indexing_semantic_search_and_privacy_isolation(test_client, monkeypatch) -> None:
    client, session_factory = test_client
    host_token, host_id = _create_user(client, "Ananya Rao", "ananya@meetmind.ai")
    guest_token, _ = _create_user(client, "Rahul Sharma", "rahul@meetmind.ai")
    outsider_token, outsider_id = _create_user(client, "Outsider User", "outsider@meetmind.ai")

    host_h = {"Authorization": f"Bearer {host_token}"}
    guest_h = {"Authorization": f"Bearer {guest_token}"}
    outsider_h = {"Authorization": f"Bearer {outsider_token}"}

    meeting, rec_id, summary_id = _seed_meeting_with_summary(
        client, session_factory, monkeypatch, host_token, host_id, guest_token
    )

    # Host checks index status (auto-indexed during summary generation + lazy transcript sync)
    status_res = client.get("/api/rag/status", headers=host_h)
    assert status_res.status_code == 200
    status_data = status_res.json()
    assert status_data["backend"] in {"usearch", "numpy_sqlite", "sqlite-numpy", "chromadb"}
    assert status_data["total_chunks"] >= 5
    assert "transcript" in status_data["counts_by_type"]
    assert "decision" in status_data["counts_by_type"]
    assert "action_item" in status_data["counts_by_type"]

    # Explicit reindex succeeds cleanly
    reindex_res = client.post("/api/rag/reindex", headers=host_h)
    assert reindex_res.status_code == 200
    assert reindex_res.json()["indexed_chunks"] == status_data["total_chunks"]

    # Semantic search returns ranked hits with meeting metadata
    search_res = client.post(
        "/api/rag/search",
        headers=host_h,
        json={"query": "When is the v2 API release shipping?", "top_k": 5},
    )
    assert search_res.status_code == 200
    search_data = search_res.json()
    assert search_data["total_hits"] >= 1
    assert any(h["meeting_id"] == meeting["id"] for h in search_data["hits"])

    # Filter by source_types=['decision']
    dec_search = client.post(
        "/api/rag/search",
        headers=host_h,
        json={
            "query": "API release decision",
            "source_types": ["decision"],
            "meeting_id": meeting["id"],
        },
    )
    assert dec_search.status_code == 200
    dec_hits = dec_search.json()["hits"]
    assert len(dec_hits) == 1
    assert dec_hits[0]["source_type"] == "decision"
    assert "Friday" in dec_hits[0]["text"]

    # Admitted guest CAN search the shared meeting
    guest_search = client.post(
        "/api/rag/search",
        headers=guest_h,
        json={"query": "migration guide docs", "meeting_id": meeting["id"]},
    )
    assert guest_search.status_code == 200
    assert guest_search.json()["total_hits"] >= 1

    # Outsider sees 0 chunks, 0 hits globally, and 403 when scoping to host's meeting or recording
    outsider_status = client.get("/api/rag/status", headers=outsider_h).json()
    assert outsider_status["total_chunks"] == 0

    outsider_global = client.post(
        "/api/rag/search",
        headers=outsider_h,
        json={"query": "v2 API release Friday"},
    ).json()
    assert outsider_global["total_hits"] == 0

    assert (
        client.post(
            "/api/rag/search",
            headers=outsider_h,
            json={"query": "API", "meeting_id": meeting["id"]},
        ).status_code
        == 403
    )
    assert (
        client.post(
            "/api/rag/search",
            headers=outsider_h,
            json={"query": "API", "recording_id": rec_id},
        ).status_code
        == 403
    )

    # Incremental sync: create & delete an outsider-private task and confirm host cannot see it
    priv_task = client.post(
        "/api/tasks",
        headers=outsider_h,
        json={"title": "Secret budget pricing review", "priority": "high"},
    ).json()
    assert (
        client.post(
            "/api/rag/search",
            headers=outsider_h,
            json={"query": "budget pricing"},
        ).json()["total_hits"]
        == 1
    )
    assert (
        client.post(
            "/api/rag/search",
            headers=host_h,
            json={"query": "Secret budget pricing review"},
        )
        .json()["hits"][0]["task_id"]
        != priv_task["id"]
    )

    # Delete summary removes summary/decision chunks for that summary_id
    assert client.delete(f"/api/summaries/{summary_id}", headers=host_h).status_code == 204
    after_del = client.post(
        "/api/rag/search",
        headers=host_h,
        json={"query": "API release", "source_types": ["decision"]},
    ).json()
    assert after_del["total_hits"] == 0


def test_rag_chatbot_sessions_multiturn_citations_and_access_control(test_client, monkeypatch) -> None:
    client, session_factory = test_client
    host_token, host_id = _create_user(client, "Priya Nair", "priya@meetmind.ai")
    outsider_token, _ = _create_user(client, "Other User", "other@meetmind.ai")
    host_h = {"Authorization": f"Bearer {host_token}"}
    outsider_h = {"Authorization": f"Bearer {outsider_token}"}

    meeting, rec_id, _ = _seed_meeting_with_summary(
        client, session_factory, monkeypatch, host_token, host_id, title="Architecture Review"
    )

    captured_calls: list[dict] = []

    def fake_answer_rag(**kwargs):
        captured_calls.append(kwargs)
        return {
            "answer": "Based on Architecture Review [1], the team decided to ship the v2 API on Friday.",
            "model": "llama-3.3-70b-versatile",
        }

    monkeypatch.setattr(groq_service, "answer_rag_question", fake_answer_rag)

    # Turn 1: general chat creates a new persisted session with citations
    res1 = client.post(
        "/api/rag/chat",
        headers=host_h,
        json={"message": "When are we shipping the v2 API?", "language": "en"},
    )
    assert res1.status_code == 200
    data1 = res1.json()
    session_id = data1["session"]["id"]
    assert data1["user_message"]["role"] == "user"
    assert data1["assistant_message"]["role"] == "assistant"
    assert "Friday" in data1["assistant_message"]["content"]
    assert len(data1["assistant_message"]["citations"]) >= 1
    assert data1["assistant_message"]["retrieved_count"] >= 1

    # Turn 2: follow-up in same session passes conversation_history
    res2 = client.post(
        "/api/rag/chat",
        headers=host_h,
        json={
            "session_id": session_id,
            "message": "And who owns the migration guide?",
            "language": "te",
        },
    )
    assert res2.status_code == 200
    assert len(captured_calls) == 2
    assert len(captured_calls[1]["conversation_history"]) == 2
    assert captured_calls[1]["target_language"] == "te"

    # List & inspect session detail
    sessions = client.get("/api/rag/sessions", headers=host_h).json()
    assert len(sessions) == 1
    assert sessions[0]["message_count"] == 4

    detail = client.get(f"/api/rag/sessions/{session_id}", headers=host_h).json()
    assert len(detail["messages"]) == 4

    # Outsider cannot read or delete host's session or chat scoped to host's meeting
    assert client.get(f"/api/rag/sessions/{session_id}", headers=outsider_h).status_code == 403
    assert client.delete(f"/api/rag/sessions/{session_id}", headers=outsider_h).status_code == 403
    assert (
        client.post(
            "/api/rag/chat",
            headers=outsider_h,
            json={"message": "What happened?", "meeting_id": meeting["id"]},
        ).status_code
        == 403
    )

    # Outsider with zero indexed data receives grounded empty-knowledge fallback without calling Groq
    prev_call_count = len(captured_calls)
    fallback_res = client.post(
        "/api/rag/chat",
        headers=outsider_h,
        json={"message": "What happened in Architecture Review?"},
    )
    assert fallback_res.status_code == 200
    assert fallback_res.json()["assistant_message"]["model_name"] == "grounded-fallback"
    assert len(captured_calls) == prev_call_count

    # Create explicit meeting-scoped session and delete it
    scoped_sess = client.post(
        "/api/rag/sessions",
        headers=host_h,
        json={"meeting_id": meeting["id"], "recording_id": rec_id, "language": "auto"},
    )
    assert scoped_sess.status_code == 201
    assert scoped_sess.json()["meeting_id"] == meeting["id"]

    assert client.delete(f"/api/rag/sessions/{session_id}", headers=host_h).status_code == 204
    assert client.get(f"/api/rag/sessions/{session_id}", headers=host_h).status_code == 404


def test_real_embedding_service_and_persistent_vector_store(tmp_path: Path) -> None:
    """Verify embedding_service and persistent vector_store rank relevant meeting chunks without mocks."""
    vector_store.clear_vector_store_cache()
    store = vector_store.NumPySQLiteVectorStore(tmp_path / "np_store")

    docs = [
        {
            "chunk_id": "d1",
            "text": "Meeting Q4 Launch: Ship v2 API release on Friday with migration guide.",
            "metadata": {"source_type": "decision", "meeting_id": 1},
        },
        {
            "chunk_id": "d2",
            "text": "Office catering menu includes pizza and salads for Tuesday lunch.",
            "metadata": {"source_type": "transcript", "meeting_id": 2},
        },
    ]
    vecs = embedding_service.embed_texts([d["text"] for d in docs])
    assert len(vecs) == 2
    assert len(vecs[0]) == 384

    store.upsert([{**d, "embedding": v} for d, v in zip(docs, vecs)])
    q_vec = embedding_service.embed_query("When does the v2 API release ship?")
    hits = store.query(q_vec, top_k=2)
    assert len(hits) == 2
    assert hits[0]["chunk_id"] == "d1"
    assert hits[0]["score"] > hits[1]["score"]
    vector_store.clear_vector_store_cache()
