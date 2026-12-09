"""Phase 9 tests: Advanced Multilingual AI, Non-Destructive Translation, Preferences, RAG & Unicode PDF Exports."""

import io
import math
import struct
import wave
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.database.base import Base
from app.database.connection import get_db
from app.main import app as fastapi_app
from app.models.issue import MeetingIssue
from app.models.recording import ProcessingJob, Recording, Transcript, TranscriptSegment
from app.services import embedding_service, groq_service, transcription_service, vector_store
from app.websocket.signaling import room_manager


def _make_sine_wav_bytes(duration_sec: float = 2.0, sample_rate: int = 16000) -> bytes:
    """Generate a real 440Hz mono PCM WAV buffer for ffmpeg chunking tests."""
    buf = io.BytesIO()
    n_frames = int(duration_sec * sample_rate)
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_frames):
            val = int(12000 * math.sin(2.0 * math.pi * 440.0 * (i / sample_rate)))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    return buf.getvalue()


def _deterministic_embed(text: str) -> list[float]:
    buckets = [
        ("release", "launch", "friday", "v2", "ship", "api", "రిలీజ్", "रिलीज़", "வெளியீடு"),
        ("decision", "decided", "నిర్ణయం", "निर्णय", "முடிவு"),
        ("task", "deadline", "action", "పని", "कार्य", "பணி"),
    ]
    low = (text or "").lower()
    vec = [0.0] * 16
    for idx, kws in enumerate(buckets):
        vec[idx] = float(sum(low.count(kw) for kw in kws)) + 0.1
    for i in range(max(0, len(low) - 1)):
        slot = 3 + (sum(ord(c) for c in low[i : i + 2]) % 13)
        vec[slot] += 0.1
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [round(v / norm, 6) for v in vec]


@pytest.fixture()
def test_client(tmp_path: Path, monkeypatch):
    """Isolated SQLite DB, upload directory, and vector store per test."""
    room_manager.admitted.clear()
    room_manager.waiting.clear()
    vector_store.clear_vector_store_cache()

    db_file = tmp_path / "test_phase9.db"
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
    settings.UPLOAD_DIR = str(tmp_path / "uploads")
    settings.CHROMA_DB_PATH = str(tmp_path / "vector_db")
    (tmp_path / "uploads" / "recordings").mkdir(parents=True, exist_ok=True)

    monkeypatch.setattr(embedding_service, "embed_texts", lambda texts: [_deterministic_embed(t) for t in texts])
    monkeypatch.setattr(embedding_service, "embed_query", lambda text: _deterministic_embed(text))

    fastapi_app.dependency_overrides[get_db] = override_get_db
    with TestClient(fastapi_app) as client:
        yield client, TestingSessionLocal

    fastapi_app.dependency_overrides.clear()
    vector_store.clear_vector_store_cache()
    settings.UPLOAD_DIR = orig_upload_dir
    settings.CHROMA_DB_PATH = orig_chroma_path
    room_manager.admitted.clear()
    room_manager.waiting.clear()
    test_engine.dispose()


def _create_user(client: TestClient, name: str, email: str, preferred_language: str = "en") -> tuple[str, int]:
    res = client.post(
        "/api/auth/register",
        json={
            "full_name": name,
            "email": email,
            "password": "Password123",
            "preferred_language": preferred_language,
        },
    )
    assert res.status_code == 201
    data = res.json()
    return data["access_token"], data["user"]["id"]


def test_15_languages_validation_preferences_and_meeting_override(test_client) -> None:
    """Verify 15 languages, unsupported language errors, expanded preferences, and per-meeting override."""
    client, _ = test_client

    caps = client.get("/api/translations/languages")
    assert caps.status_code == 200
    codes = {item["code"] for item in caps.json()["languages"]}
    assert {
        "en", "te", "hi", "ta", "kn", "ml", "bn", "mr", "ur", "es", "fr", "de", "ja", "zh", "ar"
    }.issubset(codes)

    host_token, _ = _create_user(client, "Ravi Kumar", "ravi@meetmind.ai", preferred_language="te")
    outsider_token, _ = _create_user(client, "Outsider", "out@meetmind.ai", preferred_language="en")
    host_h = {"Authorization": f"Bearer {host_token}"}
    out_h = {"Authorization": f"Bearer {outsider_token}"}

    # Verify registration persisted Telugu preferred language
    me = client.get("/api/users/me", headers=host_h).json()
    assert me["preferred_language"] == "te"
    assert me["preferences"]["interface_language"] == "te"

    # Update all Phase 9 language preferences cleanly
    upd = client.put(
        "/api/users/me/preferences",
        headers=host_h,
        json={
            "interface_language": "hi",
            "meeting_speech_language": "auto",
            "summary_output_language": "te",
            "translation_source_language": "auto",
            "translation_target_language": "ta",
            "auto_detect_language": True,
        },
    )
    assert upd.status_code == 200
    pref = upd.json()
    assert pref["interface_language"] == "hi"
    assert pref["summary_output_language"] == "te"
    assert pref["translation_source_language"] == "auto"
    assert pref["translation_target_language"] == "ta"
    assert pref["auto_detect_language"] is True

    # Unsupported language rejects with validation error (422)
    bad = client.put(
        "/api/users/me/preferences",
        headers=host_h,
        json={"interface_language": "klingon"},
    )
    assert bad.status_code == 422

    # Create meeting & override its language individually; non-host receives 403
    mtg = client.post(
        "/api/meetings",
        headers=host_h,
        json={"title": "Multilingual Townhall", "language": "en"},
    ).json()
    assert mtg["language"] == "en"

    ovr = client.patch(
        f"/api/meetings/{mtg['meeting_code']}/language",
        headers=host_h,
        json={"language": "ja"},
    )
    assert ovr.status_code == 200
    assert ovr.json()["language"] == "ja"

    assert (
        client.patch(
            f"/api/meetings/{mtg['meeting_code']}/language",
            headers=out_h,
            json={"language": "te"},
        ).status_code
        == 403
    )


@pytest.mark.parametrize(
    ("lang_code", "whisper_name", "sample_text"),
    [
        ("en", "English", "Welcome everyone to our quarterly sync."),
        ("te", "Telugu", "అందరికీ నమస్కారం, మనం ప్రాజెక్ట్ ప్రణాళిక గురించి మాట్లాడుకుందాం."),
        ("hi", "Hindi", "सभी का स्वागत है, आइए आज के लक्ष्यों पर चर्चा करें।"),
        ("ta", "Tamil", "அனைவருக்கும் வணக்கம், இன்றைய கூட்டத்தை தொடங்குவோம்."),
    ],
)
def test_multilingual_stt_en_te_hi_ta_manual_and_auto_uncertainty(
    test_client, monkeypatch, lang_code: str, whisper_name: str, sample_text: str
) -> None:
    """Verify English, Telugu, Hindi, Tamil transcription, Whisper language normalization, and manual/auto modes."""
    client, session_factory = test_client
    token, _ = _create_user(client, "Speaker Host", f"stt_{lang_code}@meetmind.ai")
    headers = {"Authorization": f"Bearer {token}"}

    wav_data = _make_sine_wav_bytes(1.5)
    up = client.post(
        "/api/recordings/upload",
        headers=headers,
        data={"title": f"Audio {lang_code}"},
        files={"file": (f"rec_{lang_code}.wav", wav_data, "audio/wav")},
    )
    assert up.status_code == 201
    rec_id = up.json()["id"]

    # Manual language test: mock Groq STT returning full Whisper language name
    monkeypatch.setattr(
        groq_service,
        "transcribe_audio_chunk",
        lambda **_kw: {
            "language": whisper_name,
            "text": sample_text,
            "model": "whisper-large-v3-turbo",
            "segments": [{"start": 0.0, "end": 1.4, "text": sample_text, "avg_logprob": -0.25}],
        },
    )

    with session_factory() as db:
        tr = Transcript(recording_id=rec_id, source_language=lang_code, status="queued")
        db.add(tr)
        db.flush()
        job = ProcessingJob(recording_id=rec_id, job_type="transcription", status="queued")
        db.add(job)
        db.commit()
        transcription_service.run_transcription_pipeline(rec_id, tr.id, job.id, db=db)

    res = client.get(f"/api/transcriptions/recordings/{rec_id}", headers=headers)
    assert res.status_code == 200
    data = res.json()
    assert data["detected_language"] == lang_code
    assert data["language_detection_uncertain"] is False
    assert data["segments"][0]["original_text"] == sample_text
    assert data["segments"][0]["detected_language"] == lang_code

    # Auto-detect uncertainty test when avg_logprob indicates low confidence (< 0.55)
    if lang_code == "te":
        monkeypatch.setattr(
            groq_service,
            "transcribe_audio_chunk",
            lambda **_kw: {
                "language": "Telugu",
                "text": sample_text,
                "model": "whisper-large-v3-turbo",
                "segments": [{"start": 0.0, "end": 1.4, "text": sample_text, "avg_logprob": -1.1}],
            },
        )
        with session_factory() as db:
            tr = db.query(Transcript).filter(Transcript.recording_id == rec_id).first()
            tr.source_language = "auto"
            tr.detected_language = None
            tr.detected_languages_json = None
            tr.status = "queued"
            job = ProcessingJob(recording_id=rec_id, job_type="transcription", status="queued")
            db.add(job)
            db.commit()
            transcription_service.run_transcription_pipeline(rec_id, tr.id, job.id, db=db)

        auto_res = client.get(f"/api/transcriptions/recordings/{rec_id}", headers=headers).json()
        assert auto_res["detected_language"] == "te"
        assert auto_res["language_detection_uncertain"] is True

    # Unsupported language on start fails cleanly with 422
    bad_start = client.post(
        f"/api/transcriptions/recordings/{rec_id}/start",
        headers=headers,
        json={"language": "unsupported_xyz"},
    )
    assert bad_start.status_code == 422


def test_complete_translation_caching_large_transcript_side_by_side_and_unicode_exports(
    test_client, monkeypatch
) -> None:
    """
    Verify:
    - Large multi-chunk transcript translation without overwriting original_text
    - Translation caching & duplicate avoidance
    - Segment, Summary (side-by-side), Action Item, Issue Report, and Chatbot translations
    - Unicode PDF (Summary, Transcript, Task, Issue, Complete Meeting Report) & UTF-8 BOM CSV exports
    - Cross-user authorization barriers (403)
    """
    client, session_factory = test_client
    owner_token, owner_id = _create_user(client, "Kavya Reddy", "kavya@meetmind.ai", preferred_language="te")
    outsider_token, _ = _create_user(client, "Stranger", "stranger@meetmind.ai", preferred_language="en")
    owner_h = {"Authorization": f"Bearer {owner_token}"}
    out_h = {"Authorization": f"Bearer {outsider_token}"}

    # Seed recording + large 55-segment transcript + summary + action item + issue
    with session_factory() as db:
        rec = Recording(
            user_id=owner_id,
            title="Annual Roadmap Review — తెలుగు / हिन्दी / தமிழ்",
            source_type="upload",
            media_type="audio",
            file_size_bytes=4096,
            mime_type="audio/wav",
            duration_seconds=360.0,
            status="completed",
        )
        db.add(rec)
        db.flush()

        tr = Transcript(
            recording_id=rec.id,
            source_language="en",
            detected_language="en",
            status="completed",
            progress_percent=100,
            total_chunks=3,
            completed_chunks=3,
            model_name="whisper-large-v3-turbo",
        )
        db.add(tr)
        db.flush()

        segments = []
        for idx in range(55):
            segments.append(
                TranscriptSegment(
                    transcript_id=tr.id,
                    recording_id=rec.id,
                    segment_index=idx,
                    speaker_label="Kavya Reddy" if idx % 2 == 0 else "Arjun Verma",
                    start_time=float(idx * 5),
                    end_time=float(idx * 5 + 4),
                    original_text=f"Segment {idx}: Ship module v2 with full Unicode compatibility.",
                    confidence=0.95,
                    needs_review=False,
                )
            )
        db.add_all(segments)
        db.flush()

        issue = MeetingIssue(
            recording_id=rec.id,
            created_by_id=owner_id,
            category="risk",
            severity="medium",
            title="Potential delay on third-party SDK",
            explanation="Vendor dependency needs buffer before release.",
            evidence_quote="Vendor SDK may arrive two days late.",
            speaker_label="Arjun Verma",
            timestamp="00:45",
            sensitivity="medium",
            detection_source="ai",
            status="open",
        )
        db.add(issue)
        db.commit()
        rec_id = rec.id
        first_seg_id = segments[0].id

    # Mock Groq translation & analysis
    translate_calls = {"count": 0}

    def fake_translate_batch(texts, source_language, target_language, **_kw):
        translate_calls["count"] += 1
        prefix = {
            "te": "తెలుగు అనువాదం",
            "hi": "हिन्दी अनुवाद",
            "ta": "தமிழ் மொழிபெயர்ப்பு",
        }.get(target_language, target_language)
        return [f"{prefix}: {t}" for t in texts]

    monkeypatch.setattr(groq_service, "translate_texts_batch", fake_translate_batch)
    monkeypatch.setattr(
        groq_service,
        "analyze_meeting_transcript",
        lambda **_kw: {
            "executive_summary": "సారాంశం: తెలుగు మరియు English లో ప్రాజెక్ట్ ప్రణాళిక ఖరారు చేయబడింది.",
            "meeting_minutes": "# సమావేశం మినిట్స్\nశుక్రవారం విడుదల చేయాలని నిర్ణయించారు.",
            "discussion_points": [
                {
                    "topic": "విడుదల తేదీ (Release Date)",
                    "details": "API v2 శుక్రవారం నాడు విడుదల అవుతుంది.",
                    "speakers": ["Kavya Reddy"],
                    "timestamp": "00:05",
                }
            ],
            "decisions": [
                {
                    "decision": "శుక్రవారం v2 API ని విడుదల చేయండి",
                    "context": "అన్ని పరీక్షలు పూర్తయ్యాయి.",
                    "owner": "Kavya Reddy",
                    "timestamp": "00:10",
                }
            ],
            "unresolved_questions": ["డాక్యుమెంటేషన్ ఎప్పుడు షేర్ చేస్తారు?"],
            "action_items": [
                {
                    "title": "యూనికోడ్ PDF రిపోర్ట్ తయారు చేయండి",
                    "description": "తెలుగు, हिन्दी, தமிழ் మద్దతును ధృవీకరించండి.",
                    "assignee_name": "Kavya Reddy",
                    "due_date": None,
                    "priority": "high",
                    "source_quote": "Segment 0",
                    "source_timestamp": "00:00",
                }
            ],
            "model": "llama-3.3-70b-versatile",
        },
    )
    monkeypatch.setattr(
        groq_service,
        "translate_meeting_summary_payload",
        lambda payload, source_language, target_language: {
            "title": payload.get("title", "Summary") + " (हिन्दी)",
            "executive_summary": "सारांश: शुक्रवार को v2 रिलीज़ करने का निर्णय लिया गया।",
            "meeting_minutes": "# मीटिंग मिनट्स\nसभी परीक्षण पूरे हुए।",
            "discussion_points": [
                {
                    "topic": "रिलीज़ तिथि",
                    "details": "API v2 शुक्रवार को लॉन्च होगा।",
                    "speakers": ["Kavya Reddy"],
                    "timestamp": "00:05",
                }
            ],
            "decisions": [
                {
                    "decision": "शुक्रवार को v2 API लॉन्च करें",
                    "context": "सभी परीक्षण सफल।",
                    "owner": "Kavya Reddy",
                    "timestamp": "00:10",
                }
            ],
            "unresolved_questions": ["दस्तावेज़ कब साझा होंगे?"],
            "action_items": [
                {
                    "id": payload["action_items"][0]["id"],
                    "title": "यूनिकोड PDF रिपोर्ट तैयार करें",
                    "description": "तेलुगु, हिन्दी और तमिल समर्थन सत्यापित करें।",
                }
            ],
        },
    )
    monkeypatch.setattr(
        groq_service,
        "translate_structured_payload",
        lambda payload, **_kw: (
            {"title": "యూనికోడ్ టాస్క్", "description": "వివరణ"}
            if "title" in payload
            else {
                "issues": [
                    {
                        **payload["issues"][0],
                        "title": "థర్డ్-పార్టీ SDK ఆలస్యం ప్రమాదం",
                        "explanation": "విడుదలకు ముందు అదనపు సమయం అవసరం.",
                    }
                ]
            }
        ),
    )

    # 1. Generate Telugu summary respecting user preference when language not specified
    sum_res = client.post(f"/api/summaries/recordings/{rec_id}/generate", headers=owner_h, json={})
    assert sum_res.status_code == 200
    summary = sum_res.json()
    assert summary["language"] == "te"
    assert "తెలుగు" in summary["executive_summary"]
    task_id = summary["action_items"][0]["id"]

    # 2. Side-by-side non-destructive summary translation into Hindi (original Telugu stays intact!)
    sbs_res = client.post(
        f"/api/translations/summaries/{summary['id']}",
        headers=owner_h,
        json={"target_language": "hi"},
    )
    assert sbs_res.status_code == 200
    sbs = sbs_res.json()
    assert sbs["original_language"] == "te"
    assert sbs["target_language"] == "hi"
    assert "తెలుగు" in sbs["original"]["executive_summary"]
    assert "हिन्दी" in sbs["translated"]["title"] or "शुक्रवार" in sbs["translated"]["executive_summary"]

    # Verify DB summary row remained Telugu!
    orig_check = client.get(f"/api/summaries/{summary['id']}", headers=owner_h).json()
    assert orig_check["language"] == "te"
    assert set(orig_check["available_translations"]) >= {"te", "hi"}

    # 3. Full large 55-segment transcript translation + cache hit on second call
    tr1 = client.post(
        f"/api/translations/recordings/{rec_id}",
        headers=owner_h,
        json={"target_language": "te"},
    )
    assert tr1.status_code == 200
    segs = tr1.json()["segments"]
    assert len(segs) == 55
    assert segs[0]["original_text"].startswith("Segment 0:")
    assert segs[0]["translated_text"].startswith("తెలుగు అనువాదం:")
    assert segs[54]["translated_text"].startswith("తెలుగు అనువాదం: Segment 54:")
    calls_after_first = translate_calls["count"]

    tr2 = client.post(
        f"/api/translations/recordings/{rec_id}",
        headers=owner_h,
        json={"target_language": "te"},
    )
    assert tr2.status_code == 200
    assert translate_calls["count"] == calls_after_first  # Served from ContentTranslation cache!

    # 4. Individual segment translation into Tamil (original preserved)
    seg_tr = client.post(
        f"/api/translations/segments/{first_seg_id}",
        headers=owner_h,
        json={"target_language": "ta"},
    )
    assert seg_tr.status_code == 200
    assert seg_tr.json()["payload"]["translated_text"].startswith("தமிழ் மொழிபெயர்ப்பு:")

    # 5. Task & Issue report translations (non-destructive)
    task_tr = client.post(f"/api/translations/tasks/{task_id}", headers=owner_h, json={"target_language": "te"})
    assert task_tr.status_code == 200
    assert task_tr.json()["payload"]["title"] == "యూనికోడ్ టాస్క్"

    iss_tr = client.post(
        f"/api/translations/issues/recordings/{rec_id}",
        headers=owner_h,
        json={"target_language": "te"},
    )
    assert iss_tr.status_code == 200
    assert "థర్డ్-పార్టీ" in iss_tr.json()["payload"]["issues"][0]["title"]

    # 6. Multilingual RAG Chatbot + message translation + authorization
    monkeypatch.setattr(
        groq_service,
        "answer_rag_question",
        lambda **_kw: {
            "answer": "సమావేశం [1] ప్రకారం, v2 API శుక్రవారం నాడు [00:05] విడుదల అవుతుంది.",
            "detected_language": "te",
            "model": "llama-3.3-70b-versatile",
        },
    )
    chat_res = client.post(
        "/api/rag/chat",
        headers=owner_h,
        json={"message": "వచ్చే రిలీజ్ ఎప్పుడు ఉంటుంది?", "language": "te"},
    )
    assert chat_res.status_code == 200
    msg_id = chat_res.json()["assistant_message"]["id"]
    assert "శుక్రవారం" in chat_res.json()["assistant_message"]["content"]

    chat_tr = client.post(
        f"/api/translations/chat-messages/{msg_id}",
        headers=owner_h,
        json={"target_language": "hi"},
    )
    assert chat_tr.status_code == 200
    assert chat_tr.json()["payload"]["translated_content"].startswith("हिन्दी अनुवाद:")

    # 7. Real Unicode PDF & CSV Exports (no mocks!)
    sum_pdf = client.get(f"/api/summaries/{summary['id']}/export?fmt=pdf", headers=owner_h)
    assert sum_pdf.status_code == 200
    assert sum_pdf.headers["content-type"].startswith("application/pdf")
    assert sum_pdf.content.startswith(b"%PDF-")

    tr_pdf = client.get(
        f"/api/transcriptions/recordings/{rec_id}/download?fmt=pdf&version=bilingual",
        headers=owner_h,
    )
    assert tr_pdf.status_code == 200
    assert tr_pdf.content.startswith(b"%PDF-")

    task_csv = client.get("/api/tasks/export?fmt=csv", headers=owner_h)
    assert task_csv.status_code == 200
    assert task_csv.content.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM for Excel Unicode scripts
    csv_text = task_csv.content.decode("utf-8-sig")
    assert "యూనికోడ్ PDF" in csv_text

    task_pdf = client.get("/api/tasks/export?fmt=pdf", headers=owner_h)
    assert task_pdf.status_code == 200
    assert task_pdf.content.startswith(b"%PDF-")

    full_report_pdf = client.get(
        f"/api/translations/reports/recordings/{rec_id}/export?fmt=pdf&lang=hi",
        headers=owner_h,
    )
    assert full_report_pdf.status_code == 200
    assert full_report_pdf.content.startswith(b"%PDF-")

    # 8. Outsider receives 403 on all translation & export routes
    assert (
        client.post(f"/api/translations/recordings/{rec_id}", headers=out_h, json={"target_language": "en"}).status_code
        == 403
    )
    assert (
        client.get(f"/api/translations/summaries/{summary['id']}/side-by-side?target_language=hi", headers=out_h).status_code
        == 403
    )
    assert (
        client.post(f"/api/translations/chat-messages/{msg_id}", headers=out_h, json={"target_language": "en"}).status_code
        == 403
    )
    assert (
        client.get(f"/api/translations/reports/recordings/{rec_id}/export?fmt=pdf", headers=out_h).status_code
        == 403
    )


def test_phase_b_telugu_hindi_bengali_translation_and_views(
    test_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Verify Telugu, Hindi, and Bengali translation alters translated_text, preserves original_text, and serves Original/Translated/Bilingual exports."""
    client, session_factory = test_client
    token, user_id = _create_user(client, "Sonia Sen", "sonia@meetmind.ai", preferred_language="en")
    headers = {"Authorization": f"Bearer {token}"}

    with session_factory() as db:
        rec = Recording(
            user_id=user_id,
            title="Product Localization Sync",
            source_type="upload",
            media_type="audio",
            file_size_bytes=2048,
            mime_type="audio/wav",
            duration_seconds=45.0,
            status="completed",
        )
        db.add(rec)
        db.flush()
        tr = Transcript(
            recording_id=rec.id,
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
                    speaker_label="Sonia Sen",
                    start_time=0.0,
                    end_time=10.0,
                    original_text="Welcome everyone to our quarterly roadmap review.",
                    confidence=0.96,
                ),
                TranscriptSegment(
                    transcript_id=tr.id,
                    recording_id=rec.id,
                    segment_index=1,
                    speaker_label="Vikram",
                    start_time=11.0,
                    end_time=22.0,
                    original_text="We will launch multilingual support next Tuesday.",
                    confidence=0.95,
                ),
            ]
        )
        db.commit()
        rec_id = rec.id

    samples = {
        "te": [
            "మా త్రైమాసిక రోడ్‌మ్యాప్ సమీక్షకు అందరికీ స్వాగతం.",
            "మేము వచ్చే మంగళవారం బహుభాషా మద్దతును ప్రారంభిస్తాము.",
        ],
        "hi": [
            "हमारी त्रैमासिक रोडमैप समीक्षा में सभी का स्वागत है।",
            "हम अगले मंगलवार को बहुभाषी समर्थन लॉन्च करेंगे।",
        ],
        "bn": [
            "আমাদের ত্রৈমাসিক রোডম্যাপ পর্যালোচনায় সবাইকে স্বাগতম।",
            "আমরা আগামী মঙ্গলবার বহুভাষিক সহায়তা চালু করব।",
        ],
    }

    def fake_translate_batch(texts, source_language, target_language, **_kw):
        assert target_language in samples
        return samples[target_language][: len(texts)]

    monkeypatch.setattr(groq_service, "translate_texts_batch", fake_translate_batch)

    for lang_code, expected_lines in samples.items():
        res = client.post(
            f"/api/transcriptions/recordings/{rec_id}/translate",
            headers=headers,
            json={"target_language": lang_code},
        )
        assert res.status_code == 200
        data = res.json()
        assert data["target_language"] == lang_code
        segs = data["segments"]
        assert len(segs) == 2
        assert segs[0]["original_text"] == "Welcome everyone to our quarterly roadmap review."
        assert segs[1]["original_text"] == "We will launch multilingual support next Tuesday."
        assert segs[0]["translated_text"] == expected_lines[0]
        assert segs[1]["translated_text"] == expected_lines[1]
        assert segs[0]["speaker_label"] == "Sonia Sen"
        assert segs[0]["start_time"] == 0.0
        assert segs[1]["speaker_label"] == "Vikram"
        assert segs[1]["start_time"] == 11.0

    # Verify Original / Translated / Bilingual downloads match latest translated language (bn)
    orig_txt = client.get(
        f"/api/transcriptions/recordings/{rec_id}/download?fmt=txt&version=original",
        headers=headers,
    )
    assert orig_txt.status_code == 200
    assert "Welcome everyone to our quarterly roadmap review." in orig_txt.text
    assert samples["bn"][0] not in orig_txt.text

    trans_txt = client.get(
        f"/api/transcriptions/recordings/{rec_id}/download?fmt=txt&version=translated&lang=bn",
        headers=headers,
    )
    assert trans_txt.status_code == 200
    assert samples["bn"][0] in trans_txt.text
    assert "Welcome everyone to our quarterly roadmap review." not in trans_txt.text

    bi_txt = client.get(
        f"/api/transcriptions/recordings/{rec_id}/download?fmt=txt&version=bilingual&lang=te",
        headers=headers,
    )
    assert bi_txt.status_code == 200
    assert "Welcome everyone to our quarterly roadmap review." in bi_txt.text
    assert samples["te"][0] in bi_txt.text

    # Verify non-Latin target with Latin/English text still translates even if detected_language matched target
    with session_factory() as db:
        tr_row = db.query(Transcript).filter(Transcript.recording_id == rec_id).first()
        tr_row.detected_language = "bn"
        db.commit()

    forced_bn = client.post(
        f"/api/transcriptions/recordings/{rec_id}/translate",
        headers=headers,
        json={"target_language": "bn", "force": True},
    )
    assert forced_bn.status_code == 200
    assert forced_bn.json()["segments"][0]["translated_text"] == samples["bn"][0]

