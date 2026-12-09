"""REST endpoints for Text-to-Audio (TTS) conversion, streaming playback, download, and history."""

from pathlib import Path
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse, StreamingResponse
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.dependencies import get_current_user, resolve_user_from_header_or_query
from app.database.connection import get_db
from app.models.tts import TtsConversion
from app.models.user import User
from app.schemas.tts import TtsConversionRead, TtsGenerateRequest, TtsLanguageVoices
from app.services import audit_service, tts_service

router = APIRouter(prefix="/api/tts", tags=["Text to Audio"])


def _tts_dir() -> Path:
    settings = get_settings()
    path = Path(settings.UPLOAD_DIR) / "tts"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _get_owned_conversion(conversion_id: int, user: User, db: Session) -> TtsConversion:
    item = db.query(TtsConversion).filter(TtsConversion.id == conversion_id).first()
    if item is None:
        raise HTTPException(status_code=404, detail="TTS conversion not found.")
    if item.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to access this TTS conversion.")
    return item


@router.get("/voices", response_model=list[TtsLanguageVoices])
def list_tts_voices(current_user: User = Depends(get_current_user)) -> list[TtsLanguageVoices]:
    """List supported neural voices across all 15 supported languages."""
    _ = current_user
    return [TtsLanguageVoices.model_validate(entry) for entry in tts_service.get_voice_catalog()]


@router.post("/generate", response_model=TtsConversionRead, status_code=201)
async def generate_tts_audio(
    payload: TtsGenerateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TtsConversionRead:
    """Convert input text into natural speech MP3 audio with language, gender, and speed options."""
    file_token = uuid.uuid4().hex[:12]
    output_path = _tts_dir() / f"tts_{current_user.id}_{file_token}.mp3"
    chunks_dir = _tts_dir() / f"tmp_{current_user.id}_{file_token}"

    auto_title = payload.text[:60].replace("\n", " ").strip()
    if len(payload.text) > 60:
        auto_title = f"{auto_title}..."
    clean_title = (payload.title or "").strip() or auto_title

    try:
        result = await tts_service.synthesize_speech_to_file(
            text=payload.text,
            language=payload.language,
            gender=payload.gender,
            voice_name=payload.voice_name,
            speed=payload.speed,
            output_path=output_path,
            chunks_dir=chunks_dir,
        )
    except Exception as exc:
        output_path.unlink(missing_ok=True)
        raise HTTPException(status_code=502, detail=f"Text-to-audio generation failed: {exc}") from exc

    record = TtsConversion(
        user_id=current_user.id,
        title=clean_title,
        input_text=payload.text,
        language=payload.language,
        voice_name=result["voice_name"],
        voice_gender=result["voice_gender"],
        speed_rate=round(float(payload.speed), 2),
        chunk_count=result["chunk_count"],
        file_path=str(output_path),
        file_size_bytes=result["file_size_bytes"],
        duration_seconds=result["duration_seconds"],
        status="completed",
    )
    db.add(record)
    db.flush()
    audit_service.record_audit(
        db,
        action="tts.generate",
        resource_type="tts_conversion",
        resource_id=record.id,
        user_id=current_user.id,
        details={"language": payload.language, "voice": result["voice_name"], "chunks": result["chunk_count"]},
    )
    db.commit()
    db.refresh(record)
    return TtsConversionRead.model_validate(record)


@router.get("/history", response_model=list[TtsConversionRead])
def list_tts_history(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TtsConversionRead]:
    """Return authenticated user's generated Text-to-Audio conversion history."""
    rows = (
        db.query(TtsConversion)
        .filter(TtsConversion.user_id == current_user.id)
        .order_by(TtsConversion.created_at.desc())
        .limit(100)
        .all()
    )
    return [TtsConversionRead.model_validate(row) for row in rows]


@router.get("/{conversion_id}/stream")
def stream_tts_audio(
    conversion_id: int,
    request: Request,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Stream synthesized MP3 audio with HTTP Range support for HTML audio players."""
    user = resolve_user_from_header_or_query(request, token, db)
    item = _get_owned_conversion(conversion_id, user, db)
    if not item.file_path or not Path(item.file_path).is_file():
        raise HTTPException(status_code=404, detail="Generated audio file not found on disk.")

    file_path = Path(item.file_path)
    file_size = file_path.stat().st_size
    if file_size == 0:
        raise HTTPException(status_code=404, detail="Generated audio file is empty.")

    range_header = request.headers.get("range")
    if range_header and range_header.startswith("bytes="):
        parts = range_header.replace("bytes=", "").split("-", 1)
        start = int(parts[0]) if parts[0] else 0
        end = int(parts[1]) if parts[1] else file_size - 1
        end = min(end, file_size - 1)
        if start > end or start >= file_size:
            raise HTTPException(status_code=416, detail="Requested range not satisfiable.")
        chunk_len = end - start + 1

        def iter_range():
            with open(file_path, "rb") as f:
                f.seek(start)
                remaining = chunk_len
                while remaining > 0:
                    data = f.read(min(64 * 1024, remaining))
                    if not data:
                        break
                    remaining -= len(data)
                    yield data

        headers = {
            "Content-Range": f"bytes {start}-{end}/{file_size}",
            "Accept-Ranges": "bytes",
            "Content-Length": str(chunk_len),
        }
        return StreamingResponse(iter_range(), status_code=206, media_type="audio/mpeg", headers=headers)

    return FileResponse(path=file_path, media_type="audio/mpeg", headers={"Accept-Ranges": "bytes"})


@router.get("/{conversion_id}/download")
def download_tts_audio(
    conversion_id: int,
    request: Request,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Download the generated MP3 speech file."""
    user = resolve_user_from_header_or_query(request, token, db)
    item = _get_owned_conversion(conversion_id, user, db)
    if not item.file_path or not Path(item.file_path).is_file():
        raise HTTPException(status_code=404, detail="Generated audio file not found on disk.")

    safe_slug = "".join(ch if ch.isalnum() or ch in ("-", "_") else "_" for ch in item.title)[:48] or f"tts_{item.id}"
    return FileResponse(
        path=Path(item.file_path),
        media_type="audio/mpeg",
        filename=f"{safe_slug}.mp3",
    )


@router.delete("/{conversion_id}")
def delete_tts_audio(
    conversion_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Delete a TTS conversion record and its MP3 file from disk."""
    item = _get_owned_conversion(conversion_id, current_user, db)
    if item.file_path:
        Path(item.file_path).unlink(missing_ok=True)
    deleted_id = item.id
    db.delete(item)
    audit_service.record_audit(
        db,
        action="tts.delete",
        resource_type="tts_conversion",
        resource_id=deleted_id,
        user_id=current_user.id,
    )
    db.commit()
    return {"message": "Text-to-audio conversion deleted."}
