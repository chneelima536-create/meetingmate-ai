"""Phase 9 centralized non-destructive multilingual translation & caching service."""

import hashlib
import json
import logging
import threading

from fastapi import HTTPException
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import ensure_utc
from app.core.languages import normalize_language_code
from app.models.issue import MeetingIssue
from app.models.rag import RagChatMessage, RagChatSession
from app.models.recording import ProcessingJob, Recording, Transcript, TranscriptSegment
from app.models.summary import ActionItem, MeetingSummary
from app.models.translation import ContentTranslation
from app.models.user import User
from app.schemas.translation import (
    ContentTranslationRead,
    SideBySideSummaryResponse,
    TranslateTextResponse,
)
from app.services import groq_service, summary_service

logger = logging.getLogger("meetmind.translation")

# Deduplication guard to prevent concurrent duplicate translation jobs for the same key
_INFLIGHT_LOCK = threading.Lock()
_INFLIGHT_KEYS: set[tuple[str, int, str]] = set()


def _compute_hash(data: object) -> str:
    raw = json.dumps(data, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _get_cached_translation(
    db: Session,
    entity_type: str,
    entity_id: int,
    target_language: str,
) -> ContentTranslation | None:
    return (
        db.query(ContentTranslation)
        .filter(
            ContentTranslation.entity_type == entity_type,
            ContentTranslation.entity_id == entity_id,
            ContentTranslation.target_language == target_language,
        )
        .first()
    )


def _upsert_translation(
    db: Session,
    entity_type: str,
    entity_id: int,
    source_language: str,
    target_language: str,
    source_hash: str,
    payload: dict,
    user_id: int,
    recording_id: int | None = None,
    meeting_id: int | None = None,
    model_name: str | None = None,
) -> ContentTranslation:
    row = _get_cached_translation(db, entity_type, entity_id, target_language)
    serialized = json.dumps(payload, ensure_ascii=False)
    if row is None:
        row = ContentTranslation(
            entity_type=entity_type,
            entity_id=entity_id,
            recording_id=recording_id,
            meeting_id=meeting_id,
            created_by_id=user_id,
            source_language=source_language or "auto",
            target_language=target_language,
            source_hash=source_hash,
            translated_payload_json=serialized,
            model_name=model_name,
        )
        db.add(row)
    else:
        row.source_language = source_language or row.source_language
        row.source_hash = source_hash
        row.translated_payload_json = serialized
        row.model_name = model_name
    db.commit()
    db.refresh(row)
    return row


def _serialize_translation(row: ContentTranslation, cached: bool = False) -> ContentTranslationRead:
    try:
        payload = json.loads(row.translated_payload_json)
    except json.JSONDecodeError:
        payload = {}
    return ContentTranslationRead(
        id=row.id,
        entity_type=row.entity_type,
        entity_id=row.entity_id,
        recording_id=row.recording_id,
        meeting_id=row.meeting_id,
        source_language=row.source_language,
        target_language=row.target_language,
        payload=payload if isinstance(payload, dict) else {},
        cached=cached,
        model_name=row.model_name,
        created_at=ensure_utc(row.created_at),
        updated_at=ensure_utc(row.updated_at),
    )


def safe_cache_transcript_translation(
    transcript: Transcript,
    target_language: str,
    user_id: int,
    db: Session,
) -> None:
    """Persist a non-destructive copy of transcript segment translations into ContentTranslation."""
    try:
        segments = sorted(transcript.segments, key=lambda s: s.segment_index)
        if not segments:
            return
        src_lang = normalize_language_code(transcript.detected_language or transcript.source_language) or "auto"
        source_hash = _compute_hash([{"id": s.id, "text": s.original_text} for s in segments])
        payload = {
            "recording_id": transcript.recording_id,
            "segments": [
                {
                    "segment_id": s.id,
                    "segment_index": s.segment_index,
                    "speaker_label": s.speaker_label,
                    "start_time": s.start_time,
                    "end_time": s.end_time,
                    "original_text": s.original_text,
                    "translated_text": s.translated_text or s.original_text,
                }
                for s in segments
            ],
        }
        _upsert_translation(
            db=db,
            entity_type="transcript",
            entity_id=transcript.id,
            source_language=src_lang,
            target_language=target_language,
            source_hash=source_hash,
            payload=payload,
            user_id=user_id,
            recording_id=transcript.recording_id,
            meeting_id=transcript.meeting_id,
            model_name=transcript.model_name,
        )
    except Exception as exc:
        logger.warning("Non-fatal transcript translation cache skipped: %s", exc)


def translate_free_text(
    text: str | None,
    texts: list[str] | None,
    source_language: str,
    target_language: str,
) -> TranslateTextResponse:
    """Translate arbitrary plain text or sections without persisting."""
    items = list(texts or [])
    if text is not None and not items:
        items = [text]
    if not items:
        raise HTTPException(status_code=400, detail="Provide 'text' or 'texts' to translate.")
    if source_language != "auto" and source_language == target_language:
        return TranslateTextResponse(
            source_language=source_language,
            target_language=target_language,
            translated_text=items[0] if text is not None else None,
            translated_texts=items,
            model_name="identity",
        )
    try:
        translated = groq_service.translate_texts_batch(
            items,
            source_language=source_language,
            target_language=target_language,
        )
    except groq_service.GroqConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Translation error: {exc}") from exc

    return TranslateTextResponse(
        source_language=source_language,
        target_language=target_language,
        translated_text=translated[0] if text is not None and translated else None,
        translated_texts=translated,
        model_name="groq",
    )


def translate_transcript_for_recording(
    recording_id: int,
    target_language: str,
    current_user: User,
    db: Session,
    source_language: str | None = None,
    force: bool = False,
) -> tuple[Transcript, bool]:
    """
    Translate all segments of a completed transcript without altering original_text.
    Uses ContentTranslation cache & duplicate-job guard to avoid redundant API calls.
    """
    summary_service.get_authorized_recording(recording_id, current_user, db)
    transcript = (
        db.query(Transcript)
        .options(joinedload(Transcript.segments))
        .filter(Transcript.recording_id == recording_id)
        .first()
    )
    if transcript is None or transcript.status != "completed":
        raise HTTPException(status_code=400, detail="Complete transcription before translating.")

    segments = sorted(transcript.segments, key=lambda s: s.segment_index)
    if not segments:
        raise HTTPException(status_code=400, detail="No transcript segments available to translate.")

    src_lang = (
        normalize_language_code(source_language)
        if source_language and source_language != "auto"
        else normalize_language_code(transcript.detected_language or transcript.source_language) or "auto"
    )
    source_hash = _compute_hash([{"id": s.id, "text": s.original_text} for s in segments])

    existing = _get_cached_translation(db, "transcript", transcript.id, target_language)
    if not force and existing is not None and existing.source_hash == source_hash:
        try:
            cached_payload = json.loads(existing.translated_payload_json)
            seg_map = {
                int(item["segment_id"]): str(item.get("translated_text") or "")
                for item in (cached_payload.get("segments") or [])
                if "segment_id" in item
            }
            if seg_map and all(s.id in seg_map for s in segments):
                for seg in segments:
                    seg.translated_text = seg_map[seg.id]
                transcript.target_language = target_language
                db.commit()
                db.refresh(transcript)
                return transcript, True
        except Exception:
            pass

    lock_key = ("transcript", transcript.id, target_language)
    with _INFLIGHT_LOCK:
        if lock_key in _INFLIGHT_KEYS:
            raise HTTPException(
                status_code=409,
                detail="Translation job for this transcript and target language is already running.",
            )
        _INFLIGHT_KEYS.add(lock_key)

    job = ProcessingJob(
        recording_id=recording_id,
        job_type="translation",
        status="running",
        progress_percent=10,
    )
    db.add(job)
    db.commit()

    try:
        has_latin_text = any(
            any("a" <= ch.lower() <= "z" for ch in (s.original_text or ""))
            for s in segments
        )
        non_latin_target = target_language in {
            "te", "hi", "ta", "kn", "ml", "bn", "mr", "ur", "ja", "zh", "ar"
        }
        same_language_skip = (
            not force
            and src_lang != "auto"
            and target_language == src_lang
            and not (non_latin_target and has_latin_text)
        )
        if same_language_skip:
            translated = [s.original_text for s in segments]
        else:
            effective_src = "auto" if (target_language == src_lang and non_latin_target and has_latin_text) else src_lang
            translated = groq_service.translate_texts_batch(
                [s.original_text for s in segments],
                source_language=effective_src,
                target_language=target_language,
            )

        for seg, tr_text in zip(segments, translated):
            seg.translated_text = tr_text
        transcript.target_language = target_language
        job.status = "completed"
        job.progress_percent = 100
        db.commit()

        payload = {
            "recording_id": recording_id,
            "segments": [
                {
                    "segment_id": s.id,
                    "segment_index": s.segment_index,
                    "speaker_label": s.speaker_label,
                    "start_time": s.start_time,
                    "end_time": s.end_time,
                    "original_text": s.original_text,
                    "translated_text": tr_text,
                }
                for s, tr_text in zip(segments, translated)
            ],
        }
        _upsert_translation(
            db=db,
            entity_type="transcript",
            entity_id=transcript.id,
            source_language=src_lang,
            target_language=target_language,
            source_hash=source_hash,
            payload=payload,
            user_id=current_user.id,
            recording_id=recording_id,
            meeting_id=transcript.meeting_id,
            model_name="groq",
        )
    except groq_service.GroqConfigError as exc:
        job.status = "failed"
        job.error_message = str(exc)
        db.commit()
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except HTTPException:
        raise
    except Exception as exc:
        job.status = "failed"
        job.error_message = str(exc)[:500]
        db.commit()
        raise HTTPException(status_code=502, detail=f"Translation error: {exc}") from exc
    finally:
        with _INFLIGHT_LOCK:
            _INFLIGHT_KEYS.discard(lock_key)

    from app.services import rag_service

    rag_service.safe_sync_recording_transcript(recording_id, db)

    refreshed = (
        db.query(Transcript)
        .options(joinedload(Transcript.segments))
        .filter(Transcript.id == transcript.id)
        .first()
    )
    return refreshed, False


def list_transcript_translations(
    recording_id: int,
    current_user: User,
    db: Session,
) -> list[ContentTranslationRead]:
    """List saved transcript translations for an authorized recording."""
    summary_service.get_authorized_recording(recording_id, current_user, db)
    transcript = db.query(Transcript).filter(Transcript.recording_id == recording_id).first()
    if transcript is None:
        return []
    rows = (
        db.query(ContentTranslation)
        .filter(
            ContentTranslation.entity_type == "transcript",
            ContentTranslation.entity_id == transcript.id,
        )
        .order_by(ContentTranslation.updated_at.desc())
        .all()
    )
    return [_serialize_translation(row) for row in rows]


def translate_single_segment(
    segment_id: int,
    target_language: str,
    current_user: User,
    db: Session,
    source_language: str | None = None,
    force: bool = False,
) -> ContentTranslationRead:
    """Translate an individual transcript section without modifying original_text."""
    segment = db.query(TranscriptSegment).filter(TranscriptSegment.id == segment_id).first()
    if segment is None:
        raise HTTPException(status_code=404, detail="Transcript segment not found.")
    rec = summary_service.get_authorized_recording(segment.recording_id, current_user, db)
    transcript = db.query(Transcript).filter(Transcript.id == segment.transcript_id).first()
    src_lang = (
        normalize_language_code(source_language)
        if source_language and source_language != "auto"
        else normalize_language_code(
            segment.detected_language
            or (transcript.detected_language if transcript else None)
            or (transcript.source_language if transcript else None)
        )
        or "auto"
    )
    source_hash = _compute_hash({"id": segment.id, "text": segment.original_text})
    cached = _get_cached_translation(db, "transcript_segment", segment.id, target_language)
    if not force and cached is not None and cached.source_hash == source_hash:
        return _serialize_translation(cached, cached=True)

    try:
        translated = groq_service.translate_texts_batch(
            [segment.original_text],
            source_language=src_lang,
            target_language=target_language,
        )
    except groq_service.GroqConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Segment translation error: {exc}") from exc

    tr_text = translated[0] if translated else segment.original_text
    row = _upsert_translation(
        db=db,
        entity_type="transcript_segment",
        entity_id=segment.id,
        source_language=src_lang,
        target_language=target_language,
        source_hash=source_hash,
        payload={
            "segment_id": segment.id,
            "speaker_label": segment.speaker_label,
            "start_time": segment.start_time,
            "end_time": segment.end_time,
            "original_text": segment.original_text,
            "translated_text": tr_text,
        },
        user_id=current_user.id,
        recording_id=segment.recording_id,
        meeting_id=rec.meeting_id,
        model_name="groq",
    )
    return _serialize_translation(row)


def _summary_to_translatable_payload(serialized) -> dict:
    return {
        "title": serialized.title,
        "executive_summary": serialized.executive_summary,
        "meeting_minutes": serialized.meeting_minutes,
        "discussion_points": [p.model_dump() for p in serialized.discussion_points],
        "decisions": [d.model_dump() for d in serialized.decisions],
        "unresolved_questions": serialized.unresolved_questions,
        "action_items": [
            {"id": t.id, "title": t.title, "description": t.description}
            for t in serialized.action_items
        ],
    }


def snapshot_summary_original_if_missing(summary: MeetingSummary, user_id: int, db: Session) -> None:
    """Ensure the summary's initial language version is preserved separately before in-place translations."""
    lang = normalize_language_code(summary.language) or summary.language or "en"
    serialized = summary_service.serialize_summary(summary)
    payload = _summary_to_translatable_payload(serialized)
    existing_any = (
        db.query(ContentTranslation)
        .filter(
            ContentTranslation.entity_type == "summary",
            ContentTranslation.entity_id == summary.id,
        )
        .first()
    )
    if existing_any is None or _get_cached_translation(db, "summary", summary.id, lang) is None:
        _upsert_translation(
            db=db,
            entity_type="summary",
            entity_id=summary.id,
            source_language=lang,
            target_language=lang,
            source_hash=_compute_hash(payload),
            payload=payload,
            user_id=user_id,
            recording_id=summary.recording_id,
            meeting_id=summary.meeting_id,
            model_name=summary.model_name,
        )


def translate_summary_side_by_side(
    summary_id: int,
    target_language: str,
    current_user: User,
    db: Session,
    source_language: str | None = None,
    force: bool = False,
) -> SideBySideSummaryResponse:
    """
    Translate a MeetingSummary separately in ContentTranslation without overwriting
    the existing summary row, enabling side-by-side original + translated comparison.
    """
    summary = summary_service.get_authorized_summary(summary_id, current_user, db)
    serialized = summary_service.serialize_summary(summary)
    original_payload = _summary_to_translatable_payload(serialized)
    src_lang = (
        normalize_language_code(source_language)
        if source_language and source_language != "auto"
        else normalize_language_code(summary.language) or summary.language or "en"
    )
    snapshot_summary_original_if_missing(summary, current_user.id, db)

    all_rows = (
        db.query(ContentTranslation)
        .filter(
            ContentTranslation.entity_type == "summary",
            ContentTranslation.entity_id == summary.id,
        )
        .order_by(ContentTranslation.created_at.asc())
        .all()
    )
    baseline_row = all_rows[0] if all_rows else None
    baseline_lang = baseline_row.target_language if baseline_row else src_lang
    try:
        baseline_payload = (
            json.loads(baseline_row.translated_payload_json) if baseline_row else original_payload
        )
    except json.JSONDecodeError:
        baseline_payload = original_payload

    source_hash = _compute_hash(original_payload)
    cached_row = _get_cached_translation(db, "summary", summary.id, target_language)
    if not force and cached_row is not None and cached_row.source_hash == source_hash:
        try:
            translated_payload = json.loads(cached_row.translated_payload_json)
            avail = [r.target_language for r in all_rows]
            return SideBySideSummaryResponse(
                summary_id=summary.id,
                recording_id=summary.recording_id,
                original_language=baseline_lang,
                target_language=target_language,
                original=baseline_payload,
                translated=translated_payload,
                available_languages=list(dict.fromkeys([baseline_lang, *avail])),
                cached=True,
                model_name=cached_row.model_name,
            )
        except json.JSONDecodeError:
            pass

    if target_language == summary.language:
        translated_payload = original_payload
        model_used = summary.model_name
    else:
        try:
            translated_payload = groq_service.translate_meeting_summary_payload(
                payload=original_payload,
                source_language=src_lang,
                target_language=target_language,
            )
            model_used = "groq"
        except groq_service.GroqConfigError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"Summary translation failed: {exc}") from exc

    _upsert_translation(
        db=db,
        entity_type="summary",
        entity_id=summary.id,
        source_language=src_lang,
        target_language=target_language,
        source_hash=source_hash,
        payload=translated_payload,
        user_id=current_user.id,
        recording_id=summary.recording_id,
        meeting_id=summary.meeting_id,
        model_name=model_used,
    )
    avail = [
        r[0]
        for r in db.query(ContentTranslation.target_language)
        .filter(ContentTranslation.entity_type == "summary", ContentTranslation.entity_id == summary.id)
        .all()
    ]
    return SideBySideSummaryResponse(
        summary_id=summary.id,
        recording_id=summary.recording_id,
        original_language=baseline_lang,
        target_language=target_language,
        original=baseline_payload,
        translated=translated_payload,
        available_languages=list(dict.fromkeys([baseline_lang, *avail])),
        cached=False,
        model_name=model_used,
    )


def translate_action_item(
    task_id: int,
    target_language: str,
    current_user: User,
    db: Session,
    source_language: str | None = None,
    force: bool = False,
) -> ContentTranslationRead:
    """Translate an action item's title and description without altering the original task."""
    task = summary_service.get_authorized_task(task_id, current_user, db)
    src_lang = normalize_language_code(source_language) or "auto"
    payload = {
        "title": task.title,
        "description": task.description or "",
    }
    source_hash = _compute_hash(payload)
    cached = _get_cached_translation(db, "action_item", task.id, target_language)
    if not force and cached is not None and cached.source_hash == source_hash:
        return _serialize_translation(cached, cached=True)

    try:
        translated = groq_service.translate_structured_payload(
            payload=payload,
            source_language=src_lang,
            target_language=target_language,
            instructions="Translate 'title' and 'description'.",
        )
    except groq_service.GroqConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Task translation failed: {exc}") from exc

    row = _upsert_translation(
        db=db,
        entity_type="action_item",
        entity_id=task.id,
        source_language=src_lang,
        target_language=target_language,
        source_hash=source_hash,
        payload={
            "id": task.id,
            "title": str(translated.get("title") or task.title).strip(),
            "description": str(translated.get("description") or task.description or "").strip() or None,
        },
        user_id=current_user.id,
        recording_id=task.recording_id,
        meeting_id=task.meeting_id,
        model_name="groq",
    )
    return _serialize_translation(row)


def translate_issue_report(
    recording_id: int,
    target_language: str,
    current_user: User,
    db: Session,
    source_language: str | None = None,
    force: bool = False,
) -> ContentTranslationRead:
    """Translate all detected issues for a recording without altering original issue rows."""
    rec = summary_service.get_authorized_recording(recording_id, current_user, db)
    issues = (
        db.query(MeetingIssue)
        .filter(MeetingIssue.recording_id == rec.id)
        .order_by(MeetingIssue.id.asc())
        .all()
    )
    if not issues:
        raise HTTPException(status_code=404, detail="No detected issues found for this recording.")

    src_lang = normalize_language_code(source_language) or "auto"
    input_payload = {
        "issues": [
            {
                "id": item.id,
                "category": item.category,
                "severity": item.severity,
                "status": item.status,
                "timestamp": item.timestamp,
                "speaker_label": item.speaker_label,
                "title": item.title,
                "explanation": item.explanation,
                "evidence_quote": item.evidence_quote,
                "resolution_note": item.resolution_note,
            }
            for item in issues
        ]
    }
    source_hash = _compute_hash(input_payload)
    cached = _get_cached_translation(db, "issue_report", rec.id, target_language)
    if not force and cached is not None and cached.source_hash == source_hash:
        return _serialize_translation(cached, cached=True)

    try:
        translated = groq_service.translate_structured_payload(
            payload=input_payload,
            source_language=src_lang,
            target_language=target_language,
            instructions="Translate 'title', 'explanation', 'evidence_quote', and 'resolution_note' for each issue.",
        )
    except groq_service.GroqConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Issue report translation failed: {exc}") from exc

    row = _upsert_translation(
        db=db,
        entity_type="issue_report",
        entity_id=rec.id,
        source_language=src_lang,
        target_language=target_language,
        source_hash=source_hash,
        payload=translated,
        user_id=current_user.id,
        recording_id=rec.id,
        meeting_id=rec.meeting_id,
        model_name="groq",
    )
    return _serialize_translation(row)


def translate_chat_message(
    message_id: int,
    target_language: str,
    current_user: User,
    db: Session,
    source_language: str | None = None,
    force: bool = False,
) -> ContentTranslationRead:
    """Translate an AI chatbot message into target_language while preserving original history."""
    msg = (
        db.query(RagChatMessage)
        .join(RagChatSession, RagChatMessage.session_id == RagChatSession.id)
        .filter(RagChatMessage.id == message_id)
        .first()
    )
    if msg is None:
        raise HTTPException(status_code=404, detail="Chat message not found.")
    sess = db.query(RagChatSession).filter(RagChatSession.id == msg.session_id).first()
    if sess is None or sess.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to access this chat message.")

    src_lang = normalize_language_code(source_language or msg.language) or "auto"
    source_hash = _compute_hash({"id": msg.id, "content": msg.content})
    cached = _get_cached_translation(db, "chat_message", msg.id, target_language)
    if not force and cached is not None and cached.source_hash == source_hash:
        return _serialize_translation(cached, cached=True)

    try:
        translated = groq_service.translate_texts_batch(
            [msg.content],
            source_language=src_lang,
            target_language=target_language,
        )
    except groq_service.GroqConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Chat translation failed: {exc}") from exc

    row = _upsert_translation(
        db=db,
        entity_type="chat_message",
        entity_id=msg.id,
        source_language=src_lang,
        target_language=target_language,
        source_hash=source_hash,
        payload={
            "message_id": msg.id,
            "original_content": msg.content,
            "translated_content": translated[0] if translated else msg.content,
        },
        user_id=current_user.id,
        recording_id=sess.recording_id,
        meeting_id=sess.meeting_id,
        model_name="groq",
    )
    return _serialize_translation(row)
