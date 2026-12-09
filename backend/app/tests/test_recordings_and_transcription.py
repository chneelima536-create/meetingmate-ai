"""Phase 4 tests for consent-based recording, chunked uploads, ffmpeg chunking, and transcription."""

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
from app.models.recording import ProcessingJob, Recording, Transcript
from app.services import groq_service, media_service, transcription_service
from app.websocket.signaling import room_manager


def _make_sine_wav_bytes(duration_sec: float = 2.0, sample_rate: int = 16000) -> bytes:
    """Generate a real audible 440Hz sine-wave PCM WAV byte buffer."""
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


@pytest.fixture()
def test_client(tmp_path: Path):
    """Isolated SQLite DB, upload dir, and clean WebSocket manager per test."""
    room_manager.admitted.clear()
    room_manager.waiting.clear()

    db_file = tmp_path / "test_phase4.db"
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
        yield client, TestingSessionLocal, tmp_path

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


def test_consent_required_and_withdrawal_stops_recording(test_client) -> None:
    client, _, _ = test_client
    host_token, _ = _create_user(client, "Host", "rechost@meetmind.ai")
    guest_token, _ = _create_user(client, "Guest", "recguest@meetmind.ai")
    host_h = {"Authorization": f"Bearer {host_token}"}
    guest_h = {"Authorization": f"Bearer {guest_token}"}

    meeting = client.post(
        "/api/meetings",
        headers=host_h,
        json={"title": "Consent Test Meeting", "waiting_room_enabled": False, "start_immediately": True},
    ).json()
    code = meeting["meeting_code"]

    assert client.post(f"/api/meetings/{code}/join", headers=guest_h).status_code == 200

    # Cannot start recording before consent
    blocked = client.post(
        f"/api/recordings/meeting/{code}/start",
        headers=host_h,
        json={"media_type": "video"},
    )
    assert blocked.status_code == 403

    with client.websocket_connect(f"/ws/meetings/{code}?token={host_token}") as host_ws:
        assert host_ws.receive_json()["type"] == "room_state"
        with client.websocket_connect(f"/ws/meetings/{code}?token={guest_token}") as guest_ws:
            assert guest_ws.receive_json()["type"] == "room_state"
            assert host_ws.receive_json()["type"] == "peer_joined"

            # Host requests consent
            req = client.post(f"/api/recordings/meeting/{code}/request-consent", headers=host_h)
            assert req.status_code == 200
            assert host_ws.receive_json()["type"] == "recording_consent_requested"
            assert guest_ws.receive_json()["type"] == "recording_consent_requested"

            # Guest declines -> start still blocked
            dec = client.post(
                f"/api/recordings/meeting/{code}/consent",
                headers=guest_h,
                json={"decision": "decline"},
            )
            assert dec.status_code == 200
            assert host_ws.receive_json()["type"] == "recording_consent_updated"
            assert guest_ws.receive_json()["type"] == "recording_consent_updated"
            assert (
                client.post(
                    f"/api/recordings/meeting/{code}/start",
                    headers=host_h,
                    json={"media_type": "audio"},
                ).status_code
                == 403
            )

            # Guest accepts -> start succeeds!
            acc = client.post(
                f"/api/recordings/meeting/{code}/consent",
                headers=guest_h,
                json={"decision": "accept"},
            )
            assert acc.status_code == 200
            assert host_ws.receive_json()["type"] == "recording_consent_updated"
            assert guest_ws.receive_json()["type"] == "recording_consent_updated"

            started = client.post(
                f"/api/recordings/meeting/{code}/start",
                headers=host_h,
                json={"media_type": "audio"},
            )
            assert started.status_code == 200
            rec_id = started.json()["id"]
            assert host_ws.receive_json()["type"] == "recording_started"
            assert guest_ws.receive_json()["type"] == "recording_started"

            # Upload media chunk & pause/resume
            wav_bytes = _make_sine_wav_bytes(1.0)
            up = client.post(
                f"/api/recordings/{rec_id}/chunks",
                headers=host_h,
                files={"chunk": ("part1.webm", wav_bytes, "audio/webm")},
            )
            assert up.status_code == 200
            assert up.json()["file_size_bytes"] == len(wav_bytes)

            assert client.post(f"/api/recordings/{rec_id}/pause", headers=host_h).status_code == 200
            assert host_ws.receive_json()["type"] == "recording_paused"
            assert guest_ws.receive_json()["type"] == "recording_paused"

            assert client.post(f"/api/recordings/{rec_id}/resume", headers=host_h).status_code == 200
            assert host_ws.receive_json()["type"] == "recording_resumed"
            assert guest_ws.receive_json()["type"] == "recording_resumed"

            # Guest withdraws consent -> recording stops immediately!
            wd = client.post(
                f"/api/recordings/meeting/{code}/consent",
                headers=guest_h,
                json={"decision": "withdraw"},
            )
            assert wd.status_code == 200
            assert wd.json()["stopped_recording_id"] == rec_id
            assert host_ws.receive_json()["type"] == "recording_consent_updated"
            assert guest_ws.receive_json()["type"] == "recording_consent_updated"
            stop_h = host_ws.receive_json()
            stop_g = guest_ws.receive_json()
            assert stop_h["type"] == "recording_stopped"
            assert stop_h["reason"] == "consent_withdrawn"
            assert stop_g["type"] == "recording_stopped"


def test_chunked_upload_stream_download_and_delete(test_client) -> None:
    client, _, _ = test_client
    token, _ = _create_user(client, "Uploader", "up@meetmind.ai")
    headers = {"Authorization": f"Bearer {token}"}

    wav_data = _make_sine_wav_bytes(1.5)
    half = len(wav_data) // 2

    init_res = client.post(
        "/api/recordings/upload/init",
        headers=headers,
        json={
            "title": "Team Sync Audio",
            "filename": "sync.wav",
            "mime_type": "audio/wav",
            "media_type": "audio",
            "source_type": "upload",
            "total_size_bytes": len(wav_data),
        },
    )
    assert init_res.status_code == 201
    rec_id = init_res.json()["id"]

    assert (
        client.post(
            f"/api/recordings/{rec_id}/chunks",
            headers=headers,
            files={"chunk": ("p1.wav", wav_data[:half], "audio/wav")},
        ).status_code
        == 200
    )
    assert (
        client.post(
            f"/api/recordings/{rec_id}/chunks",
            headers=headers,
            files={"chunk": ("p2.wav", wav_data[half:], "audio/wav")},
        ).status_code
        == 200
    )

    fin = client.post(f"/api/recordings/{rec_id}/finalize", headers=headers)
    assert fin.status_code == 200
    assert fin.json()["status"] == "ready"
    assert fin.json()["duration_seconds"] == pytest.approx(1.5, abs=0.1)

    # HTTP Range partial streaming
    stream_res = client.get(
        f"/api/recordings/{rec_id}/stream",
        headers={**headers, "Range": "bytes=0-99"},
    )
    assert stream_res.status_code == 206
    assert len(stream_res.content) == 100

    # Download
    dl_res = client.get(f"/api/recordings/{rec_id}/download", headers=headers)
    assert dl_res.status_code == 200
    assert len(dl_res.content) == len(wav_data)

    # Delete
    del_res = client.delete(f"/api/recordings/{rec_id}", headers=headers)
    assert del_res.status_code == 200
    assert client.get(f"/api/recordings/{rec_id}", headers=headers).status_code == 404


def test_ffmpeg_chunking_and_transcription_pipeline(test_client, monkeypatch) -> None:
    client, session_factory, tmp_path = test_client
    token, _ = _create_user(client, "Transcriber", "tr@meetmind.ai")
    headers = {"Authorization": f"Bearer {token}"}

    # 3-second WAV so chunk_seconds=2 produces 2 real MP3 chunks via bundled ffmpeg
    wav_data = _make_sine_wav_bytes(3.0)
    up = client.post(
        "/api/recordings/upload",
        headers=headers,
        data={"title": "Multilingual Review"},
        files={"file": ("review.wav", wav_data, "audio/wav")},
    )
    assert up.status_code == 201
    rec_id = up.json()["id"]

    # Verify real ffmpeg extraction and multi-chunk splitting
    extracted_wav = tmp_path / "check_extract.wav"
    media_service.extract_audio_to_wav(
        Path(session_factory().query(Recording).filter(Recording.id == rec_id).first().file_path),
        extracted_wav,
    )
    chunks = media_service.split_wav_into_mp3_chunks(
        extracted_wav,
        tmp_path / "check_chunks",
        chunk_seconds=2,
        overlap_seconds=0,
    )
    assert len(chunks) == 2
    assert all(c["path"].is_file() and not c["is_silent"] for c in chunks)

    # 1. Missing GROQ_API_KEY fails cleanly without fabricating text
    settings = get_settings()
    orig_key = settings.GROQ_API_KEY
    settings.GROQ_API_KEY = ""
    with session_factory() as db:
        tr = Transcript(recording_id=rec_id, source_language="en", status="queued")
        db.add(tr)
        db.flush()
        job = ProcessingJob(recording_id=rec_id, job_type="transcription", status="queued")
        db.add(job)
        db.commit()
        transcription_service.run_transcription_pipeline(rec_id, tr.id, job.id, db=db)
        db.refresh(tr)
        assert tr.status == "failed"
        assert "GROQ_API_KEY" in (tr.error_message or "")

    # 2. Successful chunked Groq STT + translation with mocked Groq calls
    settings.GROQ_API_KEY = orig_key
    monkeypatch.setattr(settings, "TRANSCRIPTION_CHUNK_SECONDS", 2)

    call_counter = {"n": 0}

    def fake_stt(chunk_path, language=None, prompt=None, max_retries=3):
        call_counter["n"] += 1
        if call_counter["n"] == 1:
            return {
                "language": "en",
                "text": "Welcome to MeetMind AI.",
                "model": "whisper-large-v3-turbo",
                "segments": [
                    {"start": 0.0, "end": 1.2, "text": "Welcome to MeetMind AI.", "avg_logprob": -0.2}
                ],
            }
        return {
            "language": "en",
            "text": "Unclear mumble",
            "model": "whisper-large-v3-turbo",
            "segments": [
                {"start": 0.1, "end": 0.9, "text": "Unclear mumble", "avg_logprob": -1.4}
            ],
        }

    def fake_translate(texts, source_language, target_language, max_retries=2):
        return [f"[{target_language}] {t}" for t in texts]

    monkeypatch.setattr(groq_service, "transcribe_audio_chunk", fake_stt)
    monkeypatch.setattr(groq_service, "translate_texts_batch", fake_translate)

    with session_factory() as db:
        tr = db.query(Transcript).filter(Transcript.recording_id == rec_id).first()
        tr.source_language = "auto"
        tr.target_language = "te"
        tr.status = "queued"
        job = db.query(ProcessingJob).filter(ProcessingJob.recording_id == rec_id).first()
        db.commit()
        transcription_service.run_transcription_pipeline(rec_id, tr.id, job.id, db=db)

    tr_res = client.get(f"/api/transcriptions/recordings/{rec_id}", headers=headers)
    assert tr_res.status_code == 200
    data = tr_res.json()
    assert data["status"] == "completed"
    assert data["detected_language"] == "en"
    assert len(data["segments"]) >= 2

    # Second segment had avg_logprob=-1.4 -> flagged for review & preserved original + separate translation
    low_seg = data["segments"][1]
    assert low_seg["needs_review"] is True
    assert low_seg["original_text"] == "Unclear mumble"
    assert low_seg["translated_text"] == "[te] Unclear mumble"

    # Edit segment text & bulk rename speaker
    edit_res = client.patch(
        f"/api/transcriptions/segments/{low_seg['id']}",
        headers=headers,
        json={"original_text": "Clarified point", "needs_review": False},
    )
    assert edit_res.status_code == 200
    assert edit_res.json()["is_edited"] is True
    assert edit_res.json()["needs_review"] is False

    rename_res = client.post(
        f"/api/transcriptions/recordings/{rec_id}/rename-speaker",
        headers=headers,
        json={"old_label": "Speaker 1", "new_label": "Ananya"},
    )
    assert rename_res.status_code == 200
    assert rename_res.json()["segments"][0]["speaker_label"] == "Ananya"

    # Download TXT & SRT
    txt_res = client.get(
        f"/api/transcriptions/recordings/{rec_id}/download?fmt=txt&version=bilingual",
        headers=headers,
    )
    assert txt_res.status_code == 200
    assert "Ananya" in txt_res.text
    assert "[te] Unclear mumble" in txt_res.text

    srt_res = client.get(
        f"/api/transcriptions/recordings/{rec_id}/download?fmt=srt&version=original",
        headers=headers,
    )
    assert srt_res.status_code == 200
    assert "-->" in srt_res.text


def test_async_job_tracking_long_audio_continuity_and_recovery(test_client, monkeypatch) -> None:
    """Verify Phase C: upload limits, job UUID tracking, 1hr+ multi-chunk timestamps/cleanup & restart recovery."""
    client, session_factory, tmp_path = test_client
    token, _ = _create_user(client, "LongAudioUser", "longaudio@meetmind.ai")
    headers = {"Authorization": f"Bearer {token}"}

    # 1. Verify 1GB upload limit & FLAC audio support
    limits_res = client.get("/api/recordings/limits", headers=headers)
    assert limits_res.status_code == 200
    assert limits_res.json()["max_upload_size_mb"] >= 1024
    assert ".flac" in limits_res.json()["allowed_audio_extensions"]

    # Audio-only WebM detection
    wav_bytes = _make_sine_wav_bytes(1.5)
    init_webm = client.post(
        "/api/recordings/upload/init",
        headers=headers,
        json={
            "title": "Long Audio Meeting",
            "filename": "voice_memo.webm",
            "mime_type": "audio/webm",
            "media_type": "audio",
            "source_type": "upload",
            "total_size_bytes": len(wav_bytes),
        },
    )
    assert init_webm.status_code == 201
    assert init_webm.json()["media_type"] == "audio"
    rec_id = init_webm.json()["id"]

    assert (
        client.post(
            f"/api/recordings/{rec_id}/chunks",
            headers=headers,
            files={"chunk": ("memo.webm", wav_bytes, "audio/webm")},
        ).status_code
        == 200
    )
    assert client.post(f"/api/recordings/{rec_id}/finalize", headers=headers).status_code == 200

    # 2. Stub background worker to verify 202 queued response, job_uuid lookup & 409 duplicate guard
    scheduled: list[tuple[int, int, int]] = []
    monkeypatch.setattr(
        transcription_service,
        "run_transcription_pipeline",
        lambda r_id, t_id, j_id: scheduled.append((r_id, t_id, j_id)),
    )

    start_res = client.post(
        f"/api/transcriptions/recordings/{rec_id}/start",
        headers=headers,
        json={"language": "auto"},
    )
    assert start_res.status_code == 202
    start_data = start_res.json()
    assert start_data["status"] == "queued"
    assert start_data["latest_job_id"] is not None
    assert start_data["latest_job_uuid"]
    assert len(scheduled) == 1

    # Duplicate queued start returns 409 Conflict
    dup_res = client.post(
        f"/api/transcriptions/recordings/{rec_id}/start",
        headers=headers,
        json={"language": "auto"},
    )
    assert dup_res.status_code == 409

    # Job status polling by UUID & recording job list
    job_res = client.get(f"/api/transcriptions/jobs/{start_data['latest_job_uuid']}", headers=headers)
    assert job_res.status_code == 200
    assert job_res.json()["status"] == "queued"
    assert job_res.json()["job_uuid"] == start_data["latest_job_uuid"]

    jobs_res = client.get(f"/api/transcriptions/recordings/{rec_id}/jobs", headers=headers)
    assert jobs_res.status_code == 200
    assert len(jobs_res.json()) == 1

    # 3. Verify startup stalled-job recovery marks queued/processing jobs as failed cleanly
    with session_factory() as db:
        recovered = transcription_service.recover_stalled_transcription_jobs(db)
        assert recovered >= 2
    job_after_recover = client.get(f"/api/transcriptions/jobs/{start_data['latest_job_uuid']}", headers=headers)
    assert job_after_recover.status_code == 200
    assert job_after_recover.json()["status"] == "failed"
    assert "re-run" in (job_after_recover.json()["error_message"] or "").lower()

    # 4. Simulate 1-hour+ multi-chunk offsets (13 chunks -> >3600s) + temp directory cleanup
    monkeypatch.undo()
    rec_upload = client.post(
        "/api/recordings/upload",
        headers=headers,
        data={"title": "One Hour Sim"},
        files={"file": ("onehour.wav", wav_bytes, "audio/wav")},
    )
    assert rec_upload.status_code == 201
    long_rec_id = rec_upload.json()["id"]

    fake_chunks = [
        {
            "index": i,
            "path": tmp_path / f"fake_chunk_{i}.mp3",
            "start_offset": float(i * 300),
            "end_offset": float(i * 300 + 300),
            "is_silent": False,
            "rms": 500.0,
        }
        for i in range(13)
    ]
    for c in fake_chunks:
        c["path"].write_bytes(b"ID3")

    monkeypatch.setattr(media_service, "extract_audio_to_wav", lambda src, dst: dst.parent.mkdir(parents=True, exist_ok=True) or dst.write_bytes(wav_bytes))
    monkeypatch.setattr(media_service, "probe_duration_seconds", lambda _p: 3900.0)
    monkeypatch.setattr(media_service, "split_wav_into_mp3_chunks", lambda **_kw: fake_chunks)
    monkeypatch.setattr(
        groq_service,
        "transcribe_audio_chunk",
        lambda chunk_path, language=None, prompt=None, max_retries=4: {
            "language": "en",
            "text": f"Segment from {chunk_path.name}",
            "model": "whisper-large-v3-turbo",
            "segments": [{"start": 1.0, "end": 4.0, "text": f"Segment from {chunk_path.name}", "avg_logprob": -0.2}],
        },
    )

    with session_factory() as db:
        tr_long = Transcript(recording_id=long_rec_id, source_language="en", status="queued")
        db.add(tr_long)
        db.flush()
        job_long = ProcessingJob(recording_id=long_rec_id, job_type="transcription", status="queued")
        db.add(job_long)
        db.commit()
        transcription_service.run_transcription_pipeline(long_rec_id, tr_long.id, job_long.id, db=db)

    long_tr_res = client.get(f"/api/transcriptions/recordings/{long_rec_id}", headers=headers)
    assert long_tr_res.status_code == 200
    long_data = long_tr_res.json()
    assert long_data["status"] == "completed"
    assert long_data["total_chunks"] == 13
    assert long_data["completed_chunks"] == 13
    assert len(long_data["segments"]) == 13
    # Verify monotonic 1hr+ timestamps (last chunk offset = 3600s + 1.0s)
    assert long_data["segments"][-1]["start_time"] == 3601.0
    # Verify temporary processing dir cleaned up on completion
    settings = get_settings()
    assert not (Path(settings.UPLOAD_DIR) / "processing" / f"rec_{long_rec_id}").exists()


def test_audio_to_text_converter_flow_history_isolation_and_pdf_export(test_client, monkeypatch) -> None:
    """Verify Phase D: Audio-to-Text Converter upload, history filter, isolation, edit & PDF export."""
    client, _session_factory, _tmp_path = test_client
    owner_token, _ = _create_user(client, "ConverterOwner", "conv_owner@meetmind.ai")
    other_token, _ = _create_user(client, "OtherUser", "conv_other@meetmind.ai")
    owner_h = {"Authorization": f"Bearer {owner_token}"}
    other_h = {"Authorization": f"Bearer {other_token}"}

    wav_bytes = _make_sine_wav_bytes(1.2)
    init_res = client.post(
        "/api/recordings/upload/init",
        headers=owner_h,
        json={
            "title": "Podcast Clip",
            "filename": "podcast_clip.wav",
            "mime_type": "audio/wav",
            "media_type": "audio",
            "source_type": "converter",
            "total_size_bytes": len(wav_bytes),
        },
    )
    assert init_res.status_code == 201
    rec_id = init_res.json()["id"]
    assert init_res.json()["source_type"] == "converter"

    assert (
        client.post(
            f"/api/recordings/{rec_id}/chunks",
            headers=owner_h,
            files={"chunk": ("clip.wav", wav_bytes, "audio/wav")},
        ).status_code
        == 200
    )
    fin_res = client.post(
        f"/api/recordings/{rec_id}/finalize",
        headers=owner_h,
        json={"duration_seconds": 1.2},
    )
    assert fin_res.status_code == 200
    assert fin_res.json()["status"] == "ready"

    monkeypatch.setattr(transcription_service, "SessionLocal", _session_factory)
    monkeypatch.setattr(
        groq_service,
        "transcribe_audio_chunk",
        lambda chunk_path, language=None, prompt=None, max_retries=4: {
            "language": "en",
            "text": "Converted speech sample.",
            "model": "whisper-large-v3-turbo",
            "segments": [{"start": 0.0, "end": 1.1, "text": "Converted speech sample.", "avg_logprob": -0.1}],
        },
    )

    started = client.post(
        f"/api/transcriptions/recordings/{rec_id}/start",
        headers=owner_h,
        json={"language": "en"},
    )
    assert started.status_code == 202

    fetched = client.get(f"/api/transcriptions/recordings/{rec_id}", headers=owner_h)
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "completed"
    assert len(fetched.json()["segments"]) == 1

    # History filtered by source_type=converter&media_type=audio returns item only for owner
    owner_hist = client.get("/api/recordings?source_type=converter&media_type=audio", headers=owner_h)
    assert owner_hist.status_code == 200
    assert any(r["id"] == rec_id for r in owner_hist.json())

    other_hist = client.get("/api/recordings?source_type=converter&media_type=audio", headers=other_h)
    assert other_hist.status_code == 200
    assert other_hist.json() == []
    assert client.get(f"/api/transcriptions/recordings/{rec_id}", headers=other_h).status_code == 403

    # Export TXT & PDF reusing transcription pipeline
    txt_dl = client.get(f"/api/transcriptions/recordings/{rec_id}/download?fmt=txt", headers=owner_h)
    assert txt_dl.status_code == 200
    assert "Converted speech sample." in txt_dl.text

    pdf_dl = client.get(f"/api/transcriptions/recordings/{rec_id}/download?fmt=pdf", headers=owner_h)
    assert pdf_dl.status_code == 200
    assert pdf_dl.content.startswith(b"%PDF")
