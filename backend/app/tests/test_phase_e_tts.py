"""Phase E tests for Text-to-Audio (TTS) voices, chunk merging, streaming, download, and history."""

import io
import math
from pathlib import Path
import struct
import subprocess
import wave

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.core.languages import SUPPORTED_LANGUAGE_CODES
from app.database.base import Base
from app.database.connection import get_db
from app.main import app as fastapi_app
from app.services import media_service, tts_service


def _make_real_mp3_bytes(tmp_dir: Path, name: str, duration_sec: float = 0.8) -> bytes:
    """Create a real valid MP3 buffer using wave + bundled ffmpeg."""
    wav_path = tmp_dir / f"{name}.wav"
    mp3_path = tmp_dir / f"{name}.mp3"
    sample_rate = 16000
    n_frames = int(duration_sec * sample_rate)
    buf = io.BytesIO()
    with wave.open(buf, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sample_rate)
        frames = bytearray()
        for i in range(n_frames):
            val = int(10000 * math.sin(2.0 * math.pi * 440.0 * (i / sample_rate)))
            frames.extend(struct.pack("<h", val))
        wf.writeframes(bytes(frames))
    wav_path.write_bytes(buf.getvalue())

    ffmpeg_exe = media_service.get_ffmpeg_exe()
    proc = subprocess.run(
        [ffmpeg_exe, "-y", "-i", str(wav_path), "-ac", "1", "-ar", "16000", "-b:a", "64k", str(mp3_path)],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert proc.returncode == 0 and mp3_path.is_file()
    return mp3_path.read_bytes()


@pytest.fixture()
def test_client(tmp_path: Path):
    """Isolated SQLite database and upload directory per test."""
    db_file = tmp_path / "test_phase_e_tts.db"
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
    (tmp_path / "uploads" / "tts").mkdir(parents=True, exist_ok=True)

    fastapi_app.dependency_overrides[get_db] = override_get_db
    with TestClient(fastapi_app) as client:
        yield client, tmp_path

    fastapi_app.dependency_overrides.clear()
    settings.UPLOAD_DIR = orig_upload_dir
    test_engine.dispose()


def _create_user(client: TestClient, name: str, email: str) -> str:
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
    return res.json()["access_token"]


def test_tts_voice_catalog_chunking_and_ffmpeg_merge(tmp_path: Path) -> None:
    """Verify all 15 languages have male & female voices, long text splits cleanly, and ffmpeg merges MP3s."""
    catalog = tts_service.get_voice_catalog()
    codes = {entry["code"] for entry in catalog}
    assert codes == SUPPORTED_LANGUAGE_CODES
    for entry in catalog:
        genders = {v["gender"] for v in entry["voices"]}
        assert "female" in genders and "male" in genders

    assert tts_service.format_speed_rate(1.0) == "+0%"
    assert tts_service.format_speed_rate(1.5) == "+50%"
    assert tts_service.format_speed_rate(0.75) == "-25%"

    long_text = "\n\n".join([f"Paragraph {i}: MeetMind AI turns meetings into actions." for i in range(120)])
    chunks = tts_service.chunk_text_for_tts(long_text, max_chars=1800)
    assert len(chunks) >= 3
    assert all(0 < len(c) <= 1800 for c in chunks)

    # Real ffmpeg concatenation test
    c1 = tmp_path / "c1.mp3"
    c2 = tmp_path / "c2.mp3"
    c1.write_bytes(_make_real_mp3_bytes(tmp_path, "part1", 0.7))
    c2.write_bytes(_make_real_mp3_bytes(tmp_path, "part2", 0.7))
    merged = tmp_path / "merged.mp3"
    tts_service.merge_mp3_chunks([c1, c2], merged)
    assert merged.is_file() and merged.stat().st_size > 1000
    dur = media_service.probe_duration_seconds(merged)
    assert dur is not None and dur >= 1.2


def test_tts_endpoints_generate_stream_download_history_and_isolation(test_client, monkeypatch) -> None:
    """Verify TTS REST endpoints with mocked Edge chunk synthesis and real ffmpeg MP3 assembly."""
    client, tmp_path = test_client
    owner_token = _create_user(client, "TtsOwner", "tts_owner@meetmind.ai")
    other_token = _create_user(client, "TtsOther", "tts_other@meetmind.ai")
    owner_h = {"Authorization": f"Bearer {owner_token}"}
    other_h = {"Authorization": f"Bearer {other_token}"}

    voices_res = client.get("/api/tts/voices", headers=owner_h)
    assert voices_res.status_code == 200
    assert len(voices_res.json()) == 15

    sample_mp3 = _make_real_mp3_bytes(tmp_path, "synth", 0.9)

    async def fake_synth_chunk(text: str, voice_id: str, rate_str: str, dest: Path) -> None:
        assert text.strip()
        assert voice_id
        assert rate_str == "+25%"
        dest.write_bytes(sample_mp3)

    monkeypatch.setattr(tts_service, "synthesize_chunk", fake_synth_chunk)

    long_script = " ".join(["Important action item summary for everyone."] * 85)
    gen_res = client.post(
        "/api/tts/generate",
        headers=owner_h,
        json={
            "title": "Team Briefing Audio",
            "text": long_script,
            "language": "te",
            "gender": "male",
            "speed": 1.25,
        },
    )
    assert gen_res.status_code == 201
    created = gen_res.json()
    conv_id = created["id"]
    assert created["voice_name"] == "te-IN-MohanNeural"
    assert created["voice_gender"] == "male"
    assert created["speed_rate"] == 1.25
    assert created["chunk_count"] >= 2
    assert created["file_size_bytes"] > 0

    # History isolation
    assert len(client.get("/api/tts/history", headers=owner_h).json()) == 1
    assert client.get("/api/tts/history", headers=other_h).json() == []
    assert client.get(f"/api/tts/{conv_id}/stream", headers=other_h).status_code == 403

    # HTTP Range streaming + full download
    range_res = client.get(
        f"/api/tts/{conv_id}/stream?token={owner_token}",
        headers={"Range": "bytes=0-99"},
    )
    assert range_res.status_code == 206
    assert len(range_res.content) == 100

    dl_res = client.get(f"/api/tts/{conv_id}/download?token={owner_token}")
    assert dl_res.status_code == 200
    assert dl_res.headers.get("content-type", "").startswith("audio/mpeg")
    assert len(dl_res.content) == created["file_size_bytes"]

    # Delete removes DB entry and disk file
    del_res = client.delete(f"/api/tts/{conv_id}", headers=owner_h)
    assert del_res.status_code == 200
    assert client.get("/api/tts/history", headers=owner_h).json() == []
    assert client.get(f"/api/tts/{conv_id}/stream", headers=owner_h).status_code == 404
