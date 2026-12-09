"""REST endpoints for Phase 5 AI meeting summaries, minutes, decisions, and exports."""

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import get_current_user
from app.core.languages import validate_supported_language
from app.database.connection import get_db
from app.models.recording import Recording
from app.models.summary import ActionItem, MeetingSummary
from app.models.user import User
from app.schemas.summary import (
    GenerateSummaryRequest,
    MeetingSummaryRead,
    SummaryUpdateRequest,
    TranslateSummaryRequest,
)
from app.services import audit_service, export_service, groq_service, summary_service, translation_service

router = APIRouter(prefix="/api/summaries", tags=["AI Summaries & Minutes"])


def _summary_query(db: Session):
    return db.query(MeetingSummary).options(
        joinedload(MeetingSummary.recording),
        joinedload(MeetingSummary.meeting),
        joinedload(MeetingSummary.action_items).joinedload(ActionItem.meeting),
        joinedload(MeetingSummary.action_items).joinedload(ActionItem.recording),
    )


@router.get("", response_model=list[MeetingSummaryRead])
def list_summaries(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[MeetingSummaryRead]:
    """List all AI meeting summaries authorized for the current user."""
    meeting_ids = summary_service.authorized_meeting_ids_for_user(current_user, db)
    query = (
        _summary_query(db)
        .outerjoin(Recording, MeetingSummary.recording_id == Recording.id)
        .filter(
            or_(
                MeetingSummary.created_by_id == current_user.id,
                Recording.user_id == current_user.id,
                MeetingSummary.meeting_id.in_(meeting_ids) if meeting_ids else False,
            )
        )
        .order_by(MeetingSummary.generated_at.desc())
    )
    rows = query.all()
    return [summary_service.serialize_summary(row) for row in rows]


@router.get("/recording/{recording_id}", response_model=MeetingSummaryRead)
def get_summary_by_recording(
    recording_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingSummaryRead:
    """Get the AI summary for a specific recording."""
    summary_service.get_authorized_recording(recording_id, current_user, db)
    row = _summary_query(db).filter(MeetingSummary.recording_id == recording_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="AI summary has not been generated for this recording yet.")
    return summary_service.serialize_summary(row)


@router.get("/{summary_id}", response_model=MeetingSummaryRead)
def get_summary_detail(
    summary_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingSummaryRead:
    """Get full details for a single AI meeting summary."""
    summary = summary_service.get_authorized_summary(summary_id, current_user, db)
    return summary_service.serialize_summary(summary)


@router.post("/recordings/{recording_id}/generate", response_model=MeetingSummaryRead)
def generate_summary(
    recording_id: int,
    payload: GenerateSummaryRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingSummaryRead:
    """Generate or regenerate AI summary, minutes, discussion points, decisions, and tasks."""
    summary = summary_service.generate_summary_for_recording(
        recording_id=recording_id,
        current_user=current_user,
        db=db,
        summary_format=payload.summary_format,
        language=payload.language,
        replace_unconfirmed_tasks=payload.replace_unconfirmed_tasks,
    )
    return summary_service.serialize_summary(summary)


@router.patch("/{summary_id}", response_model=MeetingSummaryRead)
def update_summary(
    summary_id: int,
    payload: SummaryUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingSummaryRead:
    """Edit generated summary, minutes, discussion points, decisions, or unresolved questions."""
    summary = summary_service.get_authorized_summary(summary_id, current_user, db)

    if payload.title is not None:
        summary.title = payload.title.strip()
    if payload.short_summary is not None:
        summary.short_summary = payload.short_summary.strip()
    if payload.detailed_summary is not None:
        summary.detailed_summary = payload.detailed_summary.strip()
    if payload.executive_summary is not None:
        summary.executive_summary = payload.executive_summary.strip()
    if payload.meeting_minutes is not None:
        summary.meeting_minutes = payload.meeting_minutes.strip()
    if payload.discussion_points is not None:
        summary.discussion_points_json = json.dumps(
            [p.model_dump() for p in payload.discussion_points],
            ensure_ascii=False,
        )
    if payload.decisions is not None:
        dec_list = [d.model_dump() for d in payload.decisions]
        summary.decisions_json = json.dumps(dec_list, ensure_ascii=False)
        summary_service.sync_decisions_table(summary, dec_list, db)
    if payload.unresolved_questions is not None:
        summary.unresolved_questions_json = json.dumps(
            [q.strip() for q in payload.unresolved_questions if q.strip()],
            ensure_ascii=False,
        )
    if payload.follow_up_agenda is not None:
        summary.follow_up_agenda_json = json.dumps(
            [a.strip() for a in payload.follow_up_agenda if a.strip()],
            ensure_ascii=False,
        )

    audit_service.record_audit(
        db,
        action="summary.update",
        resource_type="summary",
        resource_id=summary.id,
        user_id=current_user.id,
    )
    db.commit()
    from app.services import rag_service

    rag_service.safe_sync_summary(summary.id, db)
    refreshed = _summary_query(db).filter(MeetingSummary.id == summary.id).first()
    return summary_service.serialize_summary(refreshed)


@router.post("/{summary_id}/translate", response_model=MeetingSummaryRead)
def translate_summary(
    summary_id: int,
    payload: TranslateSummaryRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingSummaryRead:
    """Translate an existing summary, minutes, decisions, and tasks into target_language."""
    summary = summary_service.get_authorized_summary(summary_id, current_user, db)
    serialized = summary_service.serialize_summary(summary)
    translation_service.snapshot_summary_original_if_missing(summary, current_user.id, db)

    src_lang = payload.source_language or summary.language
    input_payload = {
        "short_summary": serialized.short_summary,
        "detailed_summary": serialized.detailed_summary,
        "executive_summary": serialized.executive_summary,
        "meeting_minutes": serialized.meeting_minutes,
        "discussion_points": [p.model_dump() for p in serialized.discussion_points],
        "decisions": [d.model_dump() for d in serialized.decisions],
        "unresolved_questions": serialized.unresolved_questions,
        "follow_up_agenda": serialized.follow_up_agenda,
        "action_items": [
            {"id": t.id, "title": t.title, "description": t.description}
            for t in serialized.action_items
        ],
    }

    try:
        translated = groq_service.translate_meeting_summary_payload(
            payload=input_payload,
            source_language=src_lang,
            target_language=payload.target_language,
        )
    except groq_service.GroqConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Summary translation failed: {exc}") from exc

    if translated.get("short_summary"):
        summary.short_summary = str(translated["short_summary"]).strip()
    if translated.get("detailed_summary"):
        summary.detailed_summary = str(translated["detailed_summary"]).strip()
    if translated.get("executive_summary"):
        summary.executive_summary = str(translated["executive_summary"]).strip()
    if translated.get("meeting_minutes"):
        summary.meeting_minutes = str(translated["meeting_minutes"]).strip()
    if isinstance(translated.get("discussion_points"), list):
        summary.discussion_points_json = json.dumps(
            summary_service._normalize_discussion_points(translated["discussion_points"]),
            ensure_ascii=False,
        )
    if isinstance(translated.get("decisions"), list):
        norm_dec = summary_service._normalize_decisions(translated["decisions"])
        summary.decisions_json = json.dumps(norm_dec, ensure_ascii=False)
        summary_service.sync_decisions_table(summary, norm_dec, db)
    if isinstance(translated.get("unresolved_questions"), list):
        summary.unresolved_questions_json = json.dumps(
            [str(q).strip() for q in translated["unresolved_questions"] if str(q).strip()],
            ensure_ascii=False,
        )
    if isinstance(translated.get("follow_up_agenda"), list):
        summary.follow_up_agenda_json = json.dumps(
            [str(a).strip() for a in translated["follow_up_agenda"] if str(a).strip()],
            ensure_ascii=False,
        )

    translated_tasks = translated.get("action_items")
    if isinstance(translated_tasks, list):
        by_id = {t.id: t for t in summary.action_items}
        for idx, item in enumerate(translated_tasks):
            if not isinstance(item, dict):
                continue
            target_task = by_id.get(item.get("id"))
            if target_task is None and idx < len(summary.action_items):
                target_task = summary.action_items[idx]
            if target_task is not None:
                if item.get("title"):
                    target_task.title = str(item["title"]).strip()[:250]
                if item.get("description") is not None:
                    target_task.description = str(item["description"]).strip()[:3000] or None

    summary.language = payload.target_language
    db.commit()

    translation_service._upsert_translation(
        db=db,
        entity_type="summary",
        entity_id=summary.id,
        source_language=src_lang,
        target_language=payload.target_language,
        source_hash=translation_service._compute_hash(input_payload),
        payload={"title": summary.title, **translated},
        user_id=current_user.id,
        recording_id=summary.recording_id,
        meeting_id=summary.meeting_id,
        model_name="groq",
    )

    from app.services import rag_service

    rag_service.safe_sync_summary(summary.id, db)
    refreshed = _summary_query(db).filter(MeetingSummary.id == summary.id).first()
    return summary_service.serialize_summary(refreshed)


@router.get("/{summary_id}/export")
def export_summary(
    summary_id: int,
    fmt: str = Query(default="md", pattern="^(txt|md|json|pdf)$"),
    lang: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Download an AI summary and minutes report as PDF, TXT, Markdown, or JSON."""
    summary = summary_service.get_authorized_summary(summary_id, current_user, db)
    serialized = summary_service.serialize_summary(summary)
    translated_overlay = None
    target_lang = None
    if lang:
        try:
            target_lang = validate_supported_language(lang, allow_auto=False)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        if target_lang and target_lang != summary.language:
            sbs = translation_service.translate_summary_side_by_side(
                summary_id=summary.id,
                target_language=target_lang,
                current_user=current_user,
                db=db,
            )
            translated_overlay = sbs.translated

    if fmt == "pdf":
        pdf_bytes = export_service.export_summary_pdf(
            serialized,
            translated_payload=translated_overlay,
            lang=target_lang or summary.language,
        )
        suffix = f"_{target_lang}" if target_lang else ""
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="meeting_summary_{summary.id}{suffix}.pdf"'},
        )

    if translated_overlay:
        # Apply non-destructive overlay on serialized copy for md/txt/json export
        if translated_overlay.get("executive_summary"):
            serialized.executive_summary = str(translated_overlay["executive_summary"])
        if translated_overlay.get("meeting_minutes"):
            serialized.meeting_minutes = str(translated_overlay["meeting_minutes"])
        if target_lang:
            serialized.language = target_lang

    content, media_type, filename = summary_service.format_summary_export(serialized, fmt)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.delete("/{summary_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_summary(
    summary_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete an AI summary (and its linked action items)."""
    summary = summary_service.get_authorized_summary(summary_id, current_user, db)
    is_recording_owner = bool(summary.recording and summary.recording.user_id == current_user.id)
    is_host = bool(summary.meeting and summary.meeting.host_id == current_user.id)
    if summary.created_by_id != current_user.id and not is_recording_owner and not is_host:
        raise HTTPException(status_code=403, detail="Only the summary owner or meeting host can delete this summary.")
    deleted_summary_id = summary.id
    db.delete(summary)
    db.commit()
    from app.services import rag_service

    rag_service.safe_delete_summary_vectors(deleted_summary_id)
