"""REST endpoints for Speech-to-Text transcription, translation, editing, and export."""

import json
import uuid

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Response
from fastapi.responses import PlainTextResponse
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import get_current_user
from app.core.languages import validate_supported_language
from app.database.connection import get_db
from app.models.meeting import MeetingParticipant
from app.models.recording import ProcessingJob, Recording, Transcript, TranscriptSegment
from app.models.user import User
from app.schemas.recording import (
    ProcessingJobRead,
    RenameSpeakerRequest,
    StartTranscriptionRequest,
    TranscriptRead,
    TranscriptSegmentRead,
    TranscriptSegmentUpdate,
    TranslateTranscriptRequest,
)
from app.services import export_service, transcription_service, translation_service

router = APIRouter(prefix="/api/transcriptions", tags=["Transcription"])


def _get_authorized_recording(recording_id: int, user: User, db: Session) -> Recording:
    rec = db.query(Recording).filter(Recording.id == recording_id).first()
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
    raise HTTPException(status_code=403, detail="Not authorized to access this recording.")


def _format_ts(seconds: float, srt: bool = False) -> str:
    total_ms = max(0, int(round(seconds * 1000)))
    hrs, rem = divmod(total_ms, 3600_000)
    mins, rem = divmod(rem, 60_000)
    secs, ms = divmod(rem, 1000)
    if srt:
        return f"{hrs:02d}:{mins:02d}:{secs:02d},{ms:03d}"
    return f"{hrs:02d}:{mins:02d}:{secs:02d}" if hrs > 0 else f"{mins:02d}:{secs:02d}"


def _load_transcript_with_jobs(transcript_id: int, db: Session) -> Transcript | None:
    return (
        db.query(Transcript)
        .options(
            joinedload(Transcript.segments),
            joinedload(Transcript.recording).joinedload(Recording.jobs),
        )
        .filter(Transcript.id == transcript_id)
        .first()
    )


@router.post("/recordings/{recording_id}/start", response_model=TranscriptRead, status_code=202)
def start_transcription(
    recording_id: int,
    payload: StartTranscriptionRequest,
    background_tasks: BackgroundTasks,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TranscriptRead:
    """Queue asynchronous chunked Speech-to-Text transcription for a recording."""
    rec = _get_authorized_recording(recording_id, current_user, db)
    if rec.status in ("recording", "paused", "uploading"):
        raise HTTPException(
            status_code=400,
            detail="Stop or finalize the recording before starting transcription.",
        )

    transcript = db.query(Transcript).filter(Transcript.recording_id == rec.id).first()
    if transcript is None:
        transcript = Transcript(
            recording_id=rec.id,
            meeting_id=rec.meeting_id,
            source_language=payload.language,
            target_language=payload.translate_to,
            status="queued",
            progress_percent=0,
            status_message="Queued for asynchronous background transcription...",
        )
        db.add(transcript)
        db.flush()
    else:
        if transcript.status in ("queued", "processing"):
            raise HTTPException(status_code=409, detail="Transcription is already queued or in progress.")
        transcript.source_language = payload.language
        transcript.target_language = payload.translate_to
        transcript.status = "queued"
        transcript.progress_percent = 0
        transcript.completed_chunks = 0
        transcript.total_chunks = 0
        transcript.status_message = "Queued for asynchronous background transcription..."
        transcript.error_message = None

    job = ProcessingJob(
        job_uuid=uuid.uuid4().hex,
        recording_id=rec.id,
        job_type="transcription",
        status="queued",
        status_message="Queued for asynchronous background transcription...",
        progress_percent=0,
    )
    db.add(job)
    db.commit()
    db.refresh(transcript)
    db.refresh(job)

    background_tasks.add_task(
        transcription_service.run_transcription_pipeline,
        rec.id,
        transcript.id,
        job.id,
    )

    loaded = _load_transcript_with_jobs(transcript.id, db)
    return TranscriptRead.model_validate(loaded)


@router.get("/jobs/{job_ref}", response_model=ProcessingJobRead)
def get_transcription_job_status(
    job_ref: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProcessingJobRead:
    """Retrieve background processing job status by numeric ID or UUID."""
    job = db.query(ProcessingJob).filter(ProcessingJob.job_uuid == job_ref).first()
    if job is None and job_ref.isdigit():
        job = db.query(ProcessingJob).filter(ProcessingJob.id == int(job_ref)).first()
    if job is None:
        raise HTTPException(status_code=404, detail="Processing job not found.")
    _get_authorized_recording(job.recording_id, current_user, db)
    return ProcessingJobRead.model_validate(job)


@router.get("/recordings/{recording_id}/jobs", response_model=list[ProcessingJobRead])
def list_recording_jobs(
    recording_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ProcessingJobRead]:
    """List background transcription/translation jobs for an authorized recording."""
    _get_authorized_recording(recording_id, current_user, db)
    jobs = (
        db.query(ProcessingJob)
        .filter(ProcessingJob.recording_id == recording_id)
        .order_by(ProcessingJob.id.desc())
        .all()
    )
    return [ProcessingJobRead.model_validate(j) for j in jobs]


@router.get("/recordings/{recording_id}", response_model=TranscriptRead)
def get_transcript(
    recording_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TranscriptRead:
    """Get transcript status, progress, and ordered segments for a recording."""
    _get_authorized_recording(recording_id, current_user, db)
    transcript = (
        db.query(Transcript)
        .options(
            joinedload(Transcript.segments),
            joinedload(Transcript.recording).joinedload(Recording.jobs),
        )
        .filter(Transcript.recording_id == recording_id)
        .first()
    )
    if transcript is None:
        raise HTTPException(status_code=404, detail="Transcript has not been generated yet.")
    return TranscriptRead.model_validate(transcript)


@router.post("/recordings/{recording_id}/translate", response_model=TranscriptRead)
def translate_transcript(
    recording_id: int,
    payload: TranslateTranscriptRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TranscriptRead:
    """Generate a separate cached translation for existing transcript segments without altering original_text."""
    refreshed, _cached = translation_service.translate_transcript_for_recording(
        recording_id=recording_id,
        target_language=payload.target_language,
        current_user=current_user,
        db=db,
        source_language=payload.source_language,
        force=payload.force,
    )
    return TranscriptRead.model_validate(refreshed)


@router.patch("/segments/{segment_id}", response_model=TranscriptSegmentRead)
def edit_transcript_segment(
    segment_id: int,
    payload: TranscriptSegmentUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TranscriptSegmentRead:
    """Edit transcript segment text, speaker label, or review flag."""
    segment = db.query(TranscriptSegment).filter(TranscriptSegment.id == segment_id).first()
    if segment is None:
        raise HTTPException(status_code=404, detail="Transcript segment not found.")

    _get_authorized_recording(segment.recording_id, current_user, db)

    if payload.original_text is not None:
        segment.original_text = payload.original_text.strip()
        segment.is_edited = True
    if payload.speaker_label is not None:
        segment.speaker_label = payload.speaker_label.strip()
        segment.is_edited = True
    if payload.needs_review is not None:
        segment.needs_review = payload.needs_review

    db.commit()
    db.refresh(segment)

    from app.services import rag_service

    rag_service.safe_sync_recording_transcript(segment.recording_id, db)
    return TranscriptSegmentRead.model_validate(segment)


@router.post("/recordings/{recording_id}/rename-speaker", response_model=TranscriptRead)
def rename_speaker_bulk(
    recording_id: int,
    payload: RenameSpeakerRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TranscriptRead:
    """Bulk-rename an auto-assigned speaker label across all segments of a recording."""
    _get_authorized_recording(recording_id, current_user, db)
    transcript = db.query(Transcript).filter(Transcript.recording_id == recording_id).first()
    if transcript is None:
        raise HTTPException(status_code=404, detail="Transcript not found.")

    db.query(TranscriptSegment).filter(
        TranscriptSegment.transcript_id == transcript.id,
        TranscriptSegment.speaker_label == payload.old_label.strip(),
    ).update({"speaker_label": payload.new_label.strip(), "is_edited": True})
    db.commit()

    from app.services import rag_service

    rag_service.safe_sync_recording_transcript(recording_id, db)

    refreshed = (
        db.query(Transcript)
        .options(joinedload(Transcript.segments))
        .filter(Transcript.id == transcript.id)
        .first()
    )
    return TranscriptRead.model_validate(refreshed)


@router.get("/recordings/{recording_id}/download")
def download_transcript(
    recording_id: int,
    fmt: str = Query(default="txt", pattern="^(txt|srt|pdf|json)$"),
    version: str = Query(default="original", pattern="^(original|translated|bilingual)$"),
    lang: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Download transcript as TXT, SRT, PDF, or JSON (original, translated, or bilingual)."""
    rec = _get_authorized_recording(recording_id, current_user, db)
    transcript = (
        db.query(Transcript)
        .options(joinedload(Transcript.segments))
        .filter(Transcript.recording_id == recording_id)
        .first()
    )
    if transcript is None:
        raise HTTPException(status_code=404, detail="Transcript not found.")

    segments = sorted(transcript.segments, key=lambda s: s.segment_index)
    tr_map: dict[int, str] = {}
    used_target_lang = transcript.target_language
    if lang:
        try:
            used_target_lang = validate_supported_language(lang, allow_auto=False)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if used_target_lang:
            cached_row = translation_service._get_cached_translation(
                db, "transcript", transcript.id, used_target_lang
            )
            if cached_row is None and used_target_lang != transcript.target_language:
                transcript, _ = translation_service.translate_transcript_for_recording(
                    recording_id=recording_id,
                    target_language=used_target_lang,
                    current_user=current_user,
                    db=db,
                )
                segments = sorted(transcript.segments, key=lambda s: s.segment_index)
                cached_row = translation_service._get_cached_translation(
                    db, "transcript", transcript.id, used_target_lang
                )
            if cached_row:
                try:
                    parsed = json.loads(cached_row.translated_payload_json)
                    tr_map = {
                        int(item["segment_id"]): str(item.get("translated_text") or "")
                        for item in (parsed.get("segments") or [])
                        if "segment_id" in item
                    }
                except Exception:
                    tr_map = {}

    def seg_translated(seg) -> str | None:
        return tr_map.get(seg.id) or seg.translated_text

    if fmt == "json":
        payload_data = {
            "recording_id": rec.id,
            "recording_title": rec.title,
            "source_language": transcript.source_language,
            "detected_language": transcript.detected_language,
            "target_language": used_target_lang,
            "version": version,
            "segments": [
                {
                    "id": seg.id,
                    "speaker_label": seg.speaker_label,
                    "start_time": seg.start_time,
                    "end_time": seg.end_time,
                    "original_text": seg.original_text,
                    "translated_text": seg_translated(seg),
                }
                for seg in segments
            ],
        }
        return Response(
            content=json.dumps(payload_data, ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="transcript_{rec.id}_{version}.json"'},
        )

    if fmt == "pdf":
        pdf_bytes = export_service.export_transcript_pdf(
            recording_title=rec.title,
            detected_language=transcript.detected_language or transcript.source_language,
            target_language=used_target_lang,
            segments=[
                {
                    "ts_label": f"{_format_ts(seg.start_time)} - {_format_ts(seg.end_time)}",
                    "speaker_label": seg.speaker_label,
                    "original_text": seg.original_text,
                    "translated_text": seg_translated(seg),
                }
                for seg in segments
            ],
            version=version,
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="transcript_{rec.id}_{version}.pdf"'},
        )

    lines: list[str] = []

    if fmt == "txt":
        lines.append(f"MeetMind AI Transcript — {rec.title}")
        lines.append(f"Detected/Source Language: {transcript.detected_language or transcript.source_language}")
        if used_target_lang:
            lines.append(f"Translation Language: {used_target_lang}")
        lines.append("=" * 60)
        lines.append("")

        for seg in segments:
            ts = f"[{_format_ts(seg.start_time)} - {_format_ts(seg.end_time)}]"
            review_tag = " [NEEDS REVIEW]" if seg.needs_review else ""
            tr_txt = seg_translated(seg)
            if version == "translated":
                body = tr_txt or seg.original_text
                lines.append(f"{ts} {seg.speaker_label}{review_tag}: {body}")
            elif version == "bilingual" and tr_txt:
                lines.append(f"{ts} {seg.speaker_label}{review_tag}:")
                lines.append(f"  Original:   {seg.original_text}")
                lines.append(f"  Translated: {tr_txt}")
            else:
                lines.append(f"{ts} {seg.speaker_label}{review_tag}: {seg.original_text}")
    else:
        for idx, seg in enumerate(segments, start=1):
            lines.append(str(idx))
            lines.append(f"{_format_ts(seg.start_time, srt=True)} --> {_format_ts(seg.end_time, srt=True)}")
            tr_txt = seg_translated(seg)
            if version == "translated":
                text = tr_txt or seg.original_text
            elif version == "bilingual" and tr_txt:
                text = f"{seg.original_text}\n{tr_txt}"
            else:
                text = seg.original_text
            lines.append(f"{seg.speaker_label}: {text}")
            lines.append("")

    content = "\n".join(lines)
    filename = f"transcript_{rec.id}_{version}.{fmt}"
    return PlainTextResponse(
        content=content,
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
