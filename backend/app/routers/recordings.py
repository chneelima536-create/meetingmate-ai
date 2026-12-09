"""REST endpoints for consent-based meeting recording, chunked uploads, streaming, and management."""

import shutil
import uuid
from datetime import datetime, timezone
from pathlib import Path

from fastapi import APIRouter, Depends, File, Form, HTTPException, Query, Request, UploadFile, status
from fastapi.responses import FileResponse, StreamingResponse
from jwt import InvalidTokenError
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.dependencies import ensure_utc, get_current_user
from app.core.security import decode_access_token
from app.database.connection import get_db
from app.models.meeting import Meeting, MeetingParticipant
from app.models.recording import Recording, RecordingConsent, Transcript
from app.models.user import User, UserSession
from app.schemas.meeting import validate_meeting_code_format
from app.schemas.recording import (
    RecordingConsentRead,
    RecordingConsentSubmit,
    RecordingFinalizeRequest,
    RecordingRead,
    RecordingUploadInitRequest,
    StartMeetingRecordingRequest,
)
from app.services import audit_service, media_service
from app.websocket.signaling import room_manager

router = APIRouter(prefix="/api/recordings", tags=["Recordings & Consent"])

ALLOWED_AUDIO_EXTS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
ALLOWED_VIDEO_EXTS = {".mp4", ".mov", ".webm", ".mkv"}
ALLOWED_MEDIA_EXTS = ALLOWED_AUDIO_EXTS | ALLOWED_VIDEO_EXTS


@router.get("/limits")
def get_upload_limits(current_user: User = Depends(get_current_user)) -> dict:
    """Return allowed upload extensions and max file size in MB."""
    _ = current_user
    settings = get_settings()
    return {
        "max_upload_size_mb": settings.MAX_UPLOAD_SIZE_MB,
        "allowed_audio_extensions": sorted(ALLOWED_AUDIO_EXTS),
        "allowed_video_extensions": sorted(ALLOWED_VIDEO_EXTS),
        "allowed_extensions": sorted(ALLOWED_MEDIA_EXTS),
    }


def _recordings_dir() -> Path:
    settings = get_settings()
    path = Path(settings.UPLOAD_DIR) / "recordings"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _serialize_recording(rec: Recording, db: Session) -> RecordingRead:
    meeting_code = rec.meeting.meeting_code if rec.meeting else None
    transcript = db.query(Transcript).filter(Transcript.recording_id == rec.id).first()
    return RecordingRead(
        id=rec.id,
        meeting_id=rec.meeting_id,
        meeting_code=meeting_code,
        user_id=rec.user_id,
        title=rec.title,
        source_type=rec.source_type,
        media_type=rec.media_type,
        original_filename=rec.original_filename,
        file_size_bytes=rec.file_size_bytes,
        mime_type=rec.mime_type,
        duration_seconds=rec.duration_seconds,
        status=rec.status,
        started_at=rec.started_at,
        ended_at=rec.ended_at,
        error_message=rec.error_message,
        transcript_status=transcript.status if transcript else None,
        transcript_progress=transcript.progress_percent if transcript else None,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _get_authorized_recording(recording_id: int, user: User, db: Session) -> Recording:
    rec = (
        db.query(Recording)
        .options(joinedload(Recording.meeting))
        .filter(Recording.id == recording_id)
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Recording not found.")

    if rec.user_id == user.id:
        return rec

    if rec.meeting_id is not None:
        part = (
            db.query(MeetingParticipant)
            .filter(
                MeetingParticipant.meeting_id == rec.meeting_id,
                MeetingParticipant.user_id == user.id,
                MeetingParticipant.status == "admitted",
            )
            .first()
        )
        if part is not None:
            return rec

    raise HTTPException(status_code=403, detail="You are not authorized to access this recording.")


def _resolve_user_from_header_or_query(
    request: Request,
    token: str | None,
    db: Session,
) -> User:
    """Authenticate media stream/download requests via Authorization header or ?token=."""
    auth_header = request.headers.get("authorization") or ""
    raw_token = None
    if auth_header.lower().startswith("bearer "):
        raw_token = auth_header[7:].strip()
    elif token:
        raw_token = token.strip()

    unauthorized = HTTPException(status_code=401, detail="Authentication required.")
    if not raw_token:
        raise unauthorized

    try:
        payload = decode_access_token(raw_token)
        user_id = int(payload["sub"])
        jti = str(payload["jti"])
    except (InvalidTokenError, ValueError, KeyError):
        raise unauthorized

    session = (
        db.query(UserSession)
        .filter(UserSession.jti == jti, UserSession.user_id == user_id)
        .first()
    )
    if session is None or session.is_revoked or ensure_utc(session.expires_at) <= datetime.now(timezone.utc):
        raise unauthorized

    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if user is None:
        raise unauthorized
    return user


def _get_meeting_and_admitted(meeting_code: str, user: User, db: Session) -> tuple[Meeting, MeetingParticipant]:
    try:
        normalized = validate_meeting_code_format(meeting_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    meeting = db.query(Meeting).filter(Meeting.meeting_code == normalized).first()
    if meeting is None:
        raise HTTPException(status_code=404, detail="Meeting not found.")

    part = (
        db.query(MeetingParticipant)
        .filter(
            MeetingParticipant.meeting_id == meeting.id,
            MeetingParticipant.user_id == user.id,
            MeetingParticipant.status == "admitted",
        )
        .first()
    )
    if part is None:
        raise HTTPException(status_code=403, detail="You must be admitted to this meeting.")
    return meeting, part


def _get_consents_payload(meeting_id: int, db: Session) -> list[dict]:
    rows = (
        db.query(RecordingConsent, User)
        .join(User, RecordingConsent.user_id == User.id)
        .filter(RecordingConsent.meeting_id == meeting_id)
        .order_by(RecordingConsent.created_at.asc())
        .all()
    )
    return [
        {
            "user_id": u.id,
            "full_name": u.full_name,
            "status": c.status,
            "responded_at": ensure_utc(c.responded_at).isoformat() if c.responded_at else None,
        }
        for c, u in rows
    ]


# ---------------------------------------------------------------------------
# Consent-Based Meeting Recording Controls
# ---------------------------------------------------------------------------


@router.get("/meeting/{meeting_code}/consent", response_model=list[RecordingConsentRead])
def get_meeting_recording_consents(
    meeting_code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RecordingConsentRead]:
    """Return recording consent status for participants in the meeting."""
    meeting, _ = _get_meeting_and_admitted(meeting_code, current_user, db)
    rows = (
        db.query(RecordingConsent, User)
        .join(User, RecordingConsent.user_id == User.id)
        .filter(RecordingConsent.meeting_id == meeting.id)
        .all()
    )
    return [
        RecordingConsentRead(
            user_id=u.id,
            full_name=u.full_name,
            status=c.status,
            responded_at=c.responded_at,
        )
        for c, u in rows
    ]


@router.post("/meeting/{meeting_code}/request-consent")
async def request_recording_consent(
    meeting_code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Host requests explicit recording consent from all admitted participants."""
    meeting, _ = _get_meeting_and_admitted(meeting_code, current_user, db)
    if meeting.host_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the meeting host can initiate recording.")
    if meeting.status == "completed":
        raise HTTPException(status_code=400, detail="Cannot record a completed meeting.")

    now = datetime.now(timezone.utc)
    admitted = (
        db.query(MeetingParticipant)
        .filter(
            MeetingParticipant.meeting_id == meeting.id,
            MeetingParticipant.status == "admitted",
        )
        .all()
    )

    for part in admitted:
        # Consider connected participants or host; host implicitly consents by initiating
        target_status = "accepted" if part.user_id == current_user.id else "pending"
        existing = (
            db.query(RecordingConsent)
            .filter(
                RecordingConsent.meeting_id == meeting.id,
                RecordingConsent.user_id == part.user_id,
            )
            .first()
        )
        if existing is None:
            existing = RecordingConsent(
                meeting_id=meeting.id,
                requested_by_id=current_user.id,
                user_id=part.user_id,
                status=target_status,
                responded_at=now if target_status == "accepted" else None,
            )
            db.add(existing)
        else:
            existing.requested_by_id = current_user.id
            existing.status = target_status
            existing.responded_at = now if target_status == "accepted" else None

    audit_service.record_audit(
        db,
        action="recording.consent_requested",
        resource_type="meeting",
        resource_id=meeting.meeting_code,
        user_id=current_user.id,
        details={"participant_count": len(admitted)},
    )
    db.commit()
    consents = _get_consents_payload(meeting.id, db)

    await room_manager.broadcast_recording_event(
        meeting.meeting_code,
        {
            "type": "recording_consent_requested",
            "requested_by": current_user.full_name,
            "requested_by_id": current_user.id,
            "consents": consents,
        },
    )
    return {"message": "Recording consent requested from participants.", "consents": consents}


@router.post("/meeting/{meeting_code}/consent")
async def submit_recording_consent(
    meeting_code: str,
    payload: RecordingConsentSubmit,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Participant accepts, declines, or withdraws recording consent."""
    meeting, _ = _get_meeting_and_admitted(meeting_code, current_user, db)
    now = datetime.now(timezone.utc)

    status_map = {
        "accept": "accepted",
        "decline": "declined",
        "withdraw": "withdrawn",
    }
    new_status = status_map[payload.decision]

    consent = (
        db.query(RecordingConsent)
        .filter(
            RecordingConsent.meeting_id == meeting.id,
            RecordingConsent.user_id == current_user.id,
        )
        .first()
    )
    if consent is None:
        consent = RecordingConsent(
            meeting_id=meeting.id,
            requested_by_id=meeting.host_id,
            user_id=current_user.id,
            status=new_status,
            responded_at=now,
        )
        db.add(consent)
    else:
        consent.status = new_status
        consent.responded_at = now

    # Stop any active recording immediately if required consent is declined or withdrawn
    stopped_recording_id = None
    if new_status in ("declined", "withdrawn"):
        active_rec = (
            db.query(Recording)
            .filter(
                Recording.meeting_id == meeting.id,
                Recording.status.in_(["recording", "paused"]),
            )
            .first()
        )
        if active_rec is not None:
            active_rec.ended_at = now
            if active_rec.started_at:
                active_rec.duration_seconds = round(
                    max(0.0, (now - ensure_utc(active_rec.started_at)).total_seconds()), 2
                )
            active_rec.status = "ready" if active_rec.file_size_bytes > 0 else "failed"
            if active_rec.file_size_bytes == 0:
                active_rec.error_message = "Recording stopped because consent was withdrawn before media was captured."
            stopped_recording_id = active_rec.id

    audit_service.record_audit(
        db,
        action=f"recording.consent_{new_status}",
        resource_type="meeting",
        resource_id=meeting.meeting_code,
        user_id=current_user.id,
        details={"decision": payload.decision, "stopped_recording_id": stopped_recording_id},
    )
    db.commit()
    consents = _get_consents_payload(meeting.id, db)

    await room_manager.broadcast_recording_event(
        meeting.meeting_code,
        {
            "type": "recording_consent_updated",
            "user_id": current_user.id,
            "full_name": current_user.full_name,
            "status": new_status,
            "consents": consents,
        },
    )

    if stopped_recording_id is not None:
        await room_manager.broadcast_recording_event(
            meeting.meeting_code,
            {
                "type": "recording_stopped",
                "recording_id": stopped_recording_id,
                "reason": "consent_withdrawn",
                "message": f"Recording stopped immediately because {current_user.full_name} withdrew consent.",
            },
        )

    return {"status": new_status, "consents": consents, "stopped_recording_id": stopped_recording_id}


@router.post("/meeting/{meeting_code}/start", response_model=RecordingRead)
async def start_meeting_recording(
    meeting_code: str,
    payload: StartMeetingRecordingRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordingRead:
    """Host starts meeting recording ONLY after every admitted participant has consented."""
    meeting, _ = _get_meeting_and_admitted(meeting_code, current_user, db)
    if meeting.host_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the host can start recording.")
    if meeting.status == "completed":
        raise HTTPException(status_code=400, detail="Meeting has already ended.")

    existing_active = (
        db.query(Recording)
        .filter(
            Recording.meeting_id == meeting.id,
            Recording.status.in_(["recording", "paused"]),
        )
        .first()
    )
    if existing_active is not None:
        raise HTTPException(status_code=409, detail="A recording is already active in this meeting.")

    # Verify explicit consent from all currently admitted participants
    admitted_rows = (
        db.query(MeetingParticipant, User)
        .join(User, MeetingParticipant.user_id == User.id)
        .filter(
            MeetingParticipant.meeting_id == meeting.id,
            MeetingParticipant.status == "admitted",
        )
        .all()
    )
    consents_by_user = {
        c.user_id: c.status
        for c in db.query(RecordingConsent).filter(RecordingConsent.meeting_id == meeting.id).all()
    }

    missing_or_declined = []
    for part, u in admitted_rows:
        if part.user_id == current_user.id:
            continue
        # Only require consent from participants who are either currently connected or requested
        c_status = consents_by_user.get(part.user_id, "pending")
        if c_status != "accepted":
            missing_or_declined.append(f"{u.full_name} ({c_status})")

    if missing_or_declined:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Cannot start recording without explicit consent from all participants: "
                + ", ".join(missing_or_declined)
            ),
        )

    now = datetime.now(timezone.utc)
    ext = ".webm"
    filename = f"meeting_{meeting.meeting_code}_{uuid.uuid4().hex[:10]}{ext}"
    dest_path = _recordings_dir() / filename
    dest_path.write_bytes(b"")

    mime_type = "audio/webm" if payload.media_type == "audio" else "video/webm"
    rec_title = (payload.title or "").strip() or f"{meeting.title} ({now.strftime('%Y-%m-%d %H:%M')})"

    recording = Recording(
        meeting_id=meeting.id,
        user_id=current_user.id,
        title=rec_title,
        source_type="meeting",
        media_type=payload.media_type,
        original_filename=filename,
        file_path=str(dest_path),
        file_size_bytes=0,
        mime_type=mime_type,
        status="recording",
        started_at=now,
    )
    db.add(recording)
    db.commit()
    db.refresh(recording)

    await room_manager.broadcast_recording_event(
        meeting.meeting_code,
        {
            "type": "recording_started",
            "recording_id": recording.id,
            "media_type": recording.media_type,
            "started_at": ensure_utc(now).isoformat(),
            "message": "Meeting recording started with participant consent.",
        },
    )

    refreshed = db.query(Recording).options(joinedload(Recording.meeting)).filter(Recording.id == recording.id).first()
    return _serialize_recording(refreshed, db)


@router.post("/{recording_id}/pause", response_model=RecordingRead)
async def pause_recording(
    recording_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordingRead:
    rec = _get_authorized_recording(recording_id, current_user, db)
    if rec.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the recording owner/host can pause.")
    if rec.status != "recording":
        raise HTTPException(status_code=400, detail="Recording is not currently active.")

    rec.status = "paused"
    db.commit()
    if rec.meeting:
        await room_manager.broadcast_recording_event(
            rec.meeting.meeting_code,
            {"type": "recording_paused", "recording_id": rec.id},
        )
    return _serialize_recording(rec, db)


@router.post("/{recording_id}/resume", response_model=RecordingRead)
async def resume_recording(
    recording_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordingRead:
    rec = _get_authorized_recording(recording_id, current_user, db)
    if rec.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the recording owner/host can resume.")
    if rec.status != "paused":
        raise HTTPException(status_code=400, detail="Recording is not paused.")

    rec.status = "recording"
    db.commit()
    if rec.meeting:
        await room_manager.broadcast_recording_event(
            rec.meeting.meeting_code,
            {"type": "recording_resumed", "recording_id": rec.id},
        )
    return _serialize_recording(rec, db)


@router.post("/{recording_id}/stop", response_model=RecordingRead)
async def stop_recording(
    recording_id: int,
    payload: RecordingFinalizeRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordingRead:
    rec = _get_authorized_recording(recording_id, current_user, db)
    if rec.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the recording owner/host can stop.")

    now = datetime.now(timezone.utc)
    rec.ended_at = now
    if payload and payload.duration_seconds is not None:
        rec.duration_seconds = round(payload.duration_seconds, 2)
    elif rec.file_path and Path(rec.file_path).is_file() and rec.file_size_bytes > 0:
        probed = media_service.probe_duration_seconds(Path(rec.file_path))
        if probed is not None:
            rec.duration_seconds = probed
    if rec.duration_seconds is None and rec.started_at:
        rec.duration_seconds = round(max(0.0, (now - ensure_utc(rec.started_at)).total_seconds()), 2)

    rec.status = "ready" if rec.file_size_bytes > 0 else "failed"
    if rec.file_size_bytes == 0:
        rec.error_message = "No media bytes were captured."

    db.commit()
    if rec.meeting:
        await room_manager.broadcast_recording_event(
            rec.meeting.meeting_code,
            {
                "type": "recording_stopped",
                "recording_id": rec.id,
                "reason": "host_stopped",
                "message": "Meeting recording stopped.",
            },
        )
    return _serialize_recording(rec, db)


# ---------------------------------------------------------------------------
# Chunked & Direct File Uploads
# ---------------------------------------------------------------------------


@router.post("/upload/init", response_model=RecordingRead, status_code=201)
def init_chunked_upload(
    payload: RecordingUploadInitRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordingRead:
    """Initialize a chunked upload session for large audio/video recordings."""
    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    if payload.total_size_bytes is not None and payload.total_size_bytes > max_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds the maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB} MB.",
        )

    ext = Path(payload.filename).suffix.lower()
    if ext not in ALLOWED_MEDIA_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported file format '{ext}'. Allowed: {', '.join(sorted(ALLOWED_MEDIA_EXTS))}",
        )

    meeting_id = None
    if payload.meeting_code:
        code = validate_meeting_code_format(payload.meeting_code)
        meeting = db.query(Meeting).filter(Meeting.meeting_code == code).first()
        if meeting:
            meeting_id = meeting.id

    is_audio_mime = bool(payload.mime_type and payload.mime_type.lower().startswith("audio/"))
    media_type = "audio" if (ext in ALLOWED_AUDIO_EXTS or payload.media_type == "audio" or is_audio_mime) else "video"
    safe_name = f"upload_{current_user.id}_{uuid.uuid4().hex[:12]}{ext}"
    dest = _recordings_dir() / safe_name
    dest.write_bytes(b"")

    rec = Recording(
        meeting_id=meeting_id,
        user_id=current_user.id,
        title=payload.title.strip(),
        source_type=payload.source_type,
        media_type=media_type,
        original_filename=Path(payload.filename).name,
        file_path=str(dest),
        file_size_bytes=0,
        mime_type=payload.mime_type,
        status="uploading",
    )
    db.add(rec)
    db.commit()
    refreshed = db.query(Recording).options(joinedload(Recording.meeting)).filter(Recording.id == rec.id).first()
    return _serialize_recording(refreshed, db)


@router.post("/{recording_id}/chunks", response_model=RecordingRead)
async def append_recording_chunk(
    recording_id: int,
    chunk: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordingRead:
    """Append a binary media chunk to an active recording or chunked upload."""
    rec = _get_authorized_recording(recording_id, current_user, db)
    if rec.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the recording owner can upload chunks.")
    if rec.status not in ("recording", "paused", "uploading"):
        raise HTTPException(status_code=400, detail="Recording is not accepting media chunks.")
    if not rec.file_path:
        raise HTTPException(status_code=500, detail="Recording storage path is missing.")

    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024
    dest = Path(rec.file_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    bytes_written = 0
    with open(dest, "ab") as out_file:
        while True:
            buf = await chunk.read(1024 * 1024)
            if not buf:
                break
            if rec.file_size_bytes + bytes_written + len(buf) > max_bytes:
                raise HTTPException(
                    status_code=413,
                    detail=f"Recording exceeds maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB} MB.",
                )
            out_file.write(buf)
            bytes_written += len(buf)

    rec.file_size_bytes += bytes_written
    db.commit()
    return _serialize_recording(rec, db)


@router.post("/{recording_id}/finalize", response_model=RecordingRead)
def finalize_chunked_upload(
    recording_id: int,
    payload: RecordingFinalizeRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordingRead:
    """Finalize a chunked upload and probe its media duration."""
    rec = _get_authorized_recording(recording_id, current_user, db)
    if rec.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the owner can finalize this upload.")
    if rec.file_size_bytes <= 0:
        rec.status = "failed"
        rec.error_message = "No media bytes were uploaded."
        db.commit()
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    if payload and payload.duration_seconds is not None:
        rec.duration_seconds = round(payload.duration_seconds, 2)
    elif rec.file_path and Path(rec.file_path).is_file():
        probed = media_service.probe_duration_seconds(Path(rec.file_path))
        if probed is not None:
            rec.duration_seconds = probed

    rec.status = "ready"
    db.commit()
    return _serialize_recording(rec, db)


@router.post("/upload", response_model=RecordingRead, status_code=201)
async def upload_media_file(
    title: str = Form(...),
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordingRead:
    """Direct streaming upload for audio/video recordings (MP3, WAV, M4A, AAC, OGG, MP4, MOV, WEBM, MKV)."""
    settings = get_settings()
    max_bytes = settings.MAX_UPLOAD_SIZE_MB * 1024 * 1024

    original_name = Path(file.filename or "recording.webm").name
    ext = Path(original_name).suffix.lower()
    if ext not in ALLOWED_MEDIA_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported format '{ext}'. Allowed: {', '.join(sorted(ALLOWED_MEDIA_EXTS))}",
        )

    safe_name = f"upload_{current_user.id}_{uuid.uuid4().hex[:12]}{ext}"
    dest = _recordings_dir() / safe_name

    total_bytes = 0
    try:
        with open(dest, "wb") as out_f:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                total_bytes += len(chunk)
                if total_bytes > max_bytes:
                    raise HTTPException(
                        status_code=413,
                        detail=f"File exceeds maximum allowed size of {settings.MAX_UPLOAD_SIZE_MB} MB.",
                    )
                out_f.write(chunk)
    except HTTPException:
        dest.unlink(missing_ok=True)
        raise

    if total_bytes == 0:
        dest.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="Uploaded file is empty.")

    duration = media_service.probe_duration_seconds(dest)
    is_audio_mime = bool(file.content_type and file.content_type.lower().startswith("audio/"))
    media_type = "audio" if (ext in ALLOWED_AUDIO_EXTS or is_audio_mime) else "video"

    rec = Recording(
        user_id=current_user.id,
        title=title.strip() or original_name,
        source_type="upload",
        media_type=media_type,
        original_filename=original_name,
        file_path=str(dest),
        file_size_bytes=total_bytes,
        mime_type=file.content_type or ("audio/mpeg" if media_type == "audio" else "video/mp4"),
        duration_seconds=duration,
        status="ready",
    )
    db.add(rec)
    db.commit()
    refreshed = db.query(Recording).options(joinedload(Recording.meeting)).filter(Recording.id == rec.id).first()
    return _serialize_recording(refreshed, db)


# ---------------------------------------------------------------------------
# Library, Range Streaming Playback, Download, Delete
# ---------------------------------------------------------------------------


@router.get("", response_model=list[RecordingRead])
def list_recordings(
    source_type: str | None = Query(default=None),
    media_type: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RecordingRead]:
    """List recordings owned by the user or belonging to meetings they were admitted to."""
    admitted_meeting_ids = [
        row[0]
        for row in db.query(MeetingParticipant.meeting_id)
        .filter(
            MeetingParticipant.user_id == current_user.id,
            MeetingParticipant.status == "admitted",
        )
        .all()
    ]

    query = db.query(Recording).options(joinedload(Recording.meeting))
    if admitted_meeting_ids:
        query = query.filter(
            or_(
                Recording.user_id == current_user.id,
                Recording.meeting_id.in_(admitted_meeting_ids),
            )
        )
    else:
        query = query.filter(Recording.user_id == current_user.id)

    if source_type:
        query = query.filter(Recording.source_type == source_type)
    if media_type:
        query = query.filter(Recording.media_type == media_type)

    rows = query.order_by(Recording.created_at.desc()).limit(100).all()
    return [_serialize_recording(r, db) for r in rows]


@router.get("/{recording_id}", response_model=RecordingRead)
def get_recording(
    recording_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordingRead:
    rec = _get_authorized_recording(recording_id, current_user, db)
    return _serialize_recording(rec, db)


@router.get("/{recording_id}/stream")
def stream_recording(
    recording_id: int,
    request: Request,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Stream audio/video with HTTP Range support for smooth browser playback seeking."""
    user = _resolve_user_from_header_or_query(request, token, db)
    rec = _get_authorized_recording(recording_id, user, db)
    if not rec.file_path or not Path(rec.file_path).is_file():
        raise HTTPException(status_code=404, detail="Media file not found on disk.")

    file_path = Path(rec.file_path)
    file_size = file_path.stat().st_size
    if file_size == 0:
        raise HTTPException(status_code=404, detail="Recording file is empty.")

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
        return StreamingResponse(iter_range(), status_code=206, media_type=rec.mime_type, headers=headers)

    return FileResponse(path=file_path, media_type=rec.mime_type, headers={"Accept-Ranges": "bytes"})


@router.get("/{recording_id}/download")
def download_recording(
    recording_id: int,
    request: Request,
    token: str | None = Query(default=None),
    db: Session = Depends(get_db),
):
    """Download the recording file."""
    user = _resolve_user_from_header_or_query(request, token, db)
    rec = _get_authorized_recording(recording_id, user, db)
    if not rec.file_path or not Path(rec.file_path).is_file():
        raise HTTPException(status_code=404, detail="Media file not found on disk.")

    download_name = rec.original_filename or f"recording_{rec.id}{Path(rec.file_path).suffix}"
    return FileResponse(path=Path(rec.file_path), media_type=rec.mime_type, filename=download_name)


@router.delete("/{recording_id}")
def delete_recording(
    recording_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Delete a recording, its media files, and associated transcript."""
    rec = _get_authorized_recording(recording_id, current_user, db)
    if rec.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Only the recording owner can delete it.")

    settings = get_settings()
    if rec.file_path:
        Path(rec.file_path).unlink(missing_ok=True)
    if rec.audio_path:
        Path(rec.audio_path).unlink(missing_ok=True)
    work_dir = Path(settings.UPLOAD_DIR) / "processing" / f"rec_{rec.id}"
    if work_dir.exists():
        shutil.rmtree(work_dir, ignore_errors=True)

    deleted_rec_id = rec.id
    deleted_title = rec.title
    db.delete(rec)
    audit_service.record_audit(
        db,
        action="recording.delete",
        resource_type="recording",
        resource_id=deleted_rec_id,
        user_id=current_user.id,
        details={"title": deleted_title},
    )
    db.commit()
    from app.services import rag_service

    rag_service.safe_delete_recording_vectors(deleted_rec_id)
    return {"message": "Recording deleted."}
