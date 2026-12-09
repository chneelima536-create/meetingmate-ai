"""REST endpoints for Phase 9 Multilingual Translation, Side-by-Side Views, and Reports."""

import json

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import ensure_utc, get_current_user
from app.core.languages import SUPPORTED_LANGUAGES, validate_supported_language
from app.database.connection import get_db
from app.models.issue import MeetingIssue
from app.models.recording import Transcript
from app.models.summary import MeetingSummary
from app.models.user import User
from app.schemas.recording import TranscriptRead
from app.schemas.translation import (
    ContentTranslationRead,
    SideBySideSummaryResponse,
    TranslateTextRequest,
    TranslateTextResponse,
    TranslationTargetRequest,
)
from app.services import export_service, issue_service, summary_service, translation_service

router = APIRouter(prefix="/api/translations", tags=["Multilingual & Translation"])


@router.get("/languages")
def get_language_capabilities():
    """Return all 15 supported languages and UI/STT/RTL capabilities."""
    return {"languages": SUPPORTED_LANGUAGES}


@router.post("/text", response_model=TranslateTextResponse)
def translate_text_sections(
    payload: TranslateTextRequest,
    _current_user: User = Depends(get_current_user),
) -> TranslateTextResponse:
    """Translate arbitrary text or ordered transcript/report sections."""
    return translation_service.translate_free_text(
        text=payload.text,
        texts=payload.texts,
        source_language=payload.source_language,
        target_language=payload.target_language,
    )


@router.post("/segments/{segment_id}", response_model=ContentTranslationRead)
def translate_transcript_segment(
    segment_id: int,
    payload: TranslationTargetRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ContentTranslationRead:
    """Translate an individual transcript segment without overwriting original_text."""
    return translation_service.translate_single_segment(
        segment_id=segment_id,
        target_language=payload.target_language,
        current_user=current_user,
        db=db,
        source_language=payload.source_language,
        force=payload.force,
    )


@router.post("/recordings/{recording_id}", response_model=TranscriptRead)
def translate_full_transcript(
    recording_id: int,
    payload: TranslationTargetRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TranscriptRead:
    """Translate a complete transcript separately from original_text."""
    refreshed, _cached = translation_service.translate_transcript_for_recording(
        recording_id=recording_id,
        target_language=payload.target_language,
        current_user=current_user,
        db=db,
        source_language=payload.source_language,
        force=payload.force,
    )
    return TranscriptRead.model_validate(refreshed)


@router.get("/recordings/{recording_id}", response_model=list[ContentTranslationRead])
def list_recording_translations(
    recording_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ContentTranslationRead]:
    """List saved transcript translations for a recording."""
    return translation_service.list_transcript_translations(recording_id, current_user, db)


@router.post("/summaries/{summary_id}", response_model=SideBySideSummaryResponse)
def translate_summary_non_destructive(
    summary_id: int,
    payload: TranslationTargetRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SideBySideSummaryResponse:
    """Translate summary, minutes, discussion points, decisions, and tasks for side-by-side comparison."""
    return translation_service.translate_summary_side_by_side(
        summary_id=summary_id,
        target_language=payload.target_language,
        current_user=current_user,
        db=db,
        source_language=payload.source_language,
        force=payload.force,
    )


@router.get("/summaries/{summary_id}/side-by-side", response_model=SideBySideSummaryResponse)
def get_summary_side_by_side(
    summary_id: int,
    target_language: str = Query(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> SideBySideSummaryResponse:
    """Fetch or generate side-by-side original and translated summary comparison."""
    checked = validate_supported_language(target_language, allow_auto=False)
    if not checked:
        raise HTTPException(status_code=400, detail="target_language is required.")
    return translation_service.translate_summary_side_by_side(
        summary_id=summary_id,
        target_language=checked,
        current_user=current_user,
        db=db,
    )


@router.post("/tasks/{task_id}", response_model=ContentTranslationRead)
def translate_task(
    task_id: int,
    payload: TranslationTargetRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ContentTranslationRead:
    """Translate an action item title and description without altering the original record."""
    return translation_service.translate_action_item(
        task_id=task_id,
        target_language=payload.target_language,
        current_user=current_user,
        db=db,
        source_language=payload.source_language,
        force=payload.force,
    )


@router.post("/issues/recordings/{recording_id}", response_model=ContentTranslationRead)
def translate_recording_issues(
    recording_id: int,
    payload: TranslationTargetRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ContentTranslationRead:
    """Translate issue detection findings for a recording into target_language."""
    return translation_service.translate_issue_report(
        recording_id=recording_id,
        target_language=payload.target_language,
        current_user=current_user,
        db=db,
        source_language=payload.source_language,
        force=payload.force,
    )


@router.post("/chat-messages/{message_id}", response_model=ContentTranslationRead)
def translate_chatbot_message(
    message_id: int,
    payload: TranslationTargetRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ContentTranslationRead:
    """Translate a saved RAG chatbot message into target_language."""
    return translation_service.translate_chat_message(
        message_id=message_id,
        target_language=payload.target_language,
        current_user=current_user,
        db=db,
        source_language=payload.source_language,
        force=payload.force,
    )


@router.get("/reports/recordings/{recording_id}/export")
def export_complete_meeting_report(
    recording_id: int,
    fmt: str = Query(default="pdf", pattern="^(pdf|md|txt)$"),
    lang: str | None = Query(default=None),
    include_transcript: bool = Query(default=True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Export a complete multilingual meeting report (summary, minutes, decisions, tasks, issues, transcript)."""
    rec = summary_service.get_authorized_recording(recording_id, current_user, db)
    target_lang = None
    if lang:
        try:
            target_lang = validate_supported_language(lang, allow_auto=False)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    transcript = (
        db.query(Transcript)
        .options(joinedload(Transcript.segments))
        .filter(Transcript.recording_id == rec.id)
        .first()
    )
    summary = (
        db.query(MeetingSummary)
        .options(
            joinedload(MeetingSummary.recording),
            joinedload(MeetingSummary.meeting),
            joinedload(MeetingSummary.action_items),
        )
        .filter(MeetingSummary.recording_id == rec.id)
        .first()
    )
    issues = (
        db.query(MeetingIssue)
        .filter(MeetingIssue.recording_id == rec.id)
        .order_by(MeetingIssue.id.asc())
        .all()
    )

    sections: list[tuple[str, str]] = []
    used_lang = target_lang or (summary.language if summary else None) or (
        transcript.detected_language if transcript else None
    ) or current_user.preferred_language or "en"

    # 1. Summary & Minutes (in target_lang if requested)
    if summary is not None:
        serialized_sum = summary_service.serialize_summary(summary)
        sum_payload = None
        if target_lang and target_lang != summary.language:
            sbs = translation_service.translate_summary_side_by_side(
                summary_id=summary.id,
                target_language=target_lang,
                current_user=current_user,
                db=db,
            )
            sum_payload = sbs.translated
        data = sum_payload or {}
        sections.append(("Executive Summary", str(data.get("executive_summary") or serialized_sum.executive_summary)))
        sections.append(("Meeting Minutes", str(data.get("meeting_minutes") or serialized_sum.meeting_minutes)))
        decs = data.get("decisions") if isinstance(data.get("decisions"), list) else [d.model_dump() for d in serialized_sum.decisions]
        if decs:
            sections.append(
                (
                    "Key Decisions",
                    "\n".join(f"- {d.get('decision', '')}" for d in decs),
                )
            )
        if serialized_sum.action_items:
            tr_items = data.get("action_items") if isinstance(data.get("action_items"), list) else []
            tr_map = {item.get("id"): item for item in tr_items if isinstance(item, dict) and item.get("id")}
            ai_lines = []
            for idx, t in enumerate(serialized_sum.action_items, start=1):
                tr_t = tr_map.get(t.id, {})
                due = ensure_utc(t.due_date).strftime("%Y-%m-%d") if t.due_date else "No deadline"
                ai_lines.append(
                    f"{idx}. [{t.status.upper()}] {tr_t.get('title') or t.title} | {t.assignee_name or 'Unassigned'} | {due}"
                )
            sections.append(("Action Items", "\n".join(ai_lines)))

    # 2. Issue Report
    if issues:
        issue_items = [
            {
                "severity": i.severity,
                "category": i.category,
                "status": i.status,
                "timestamp": i.timestamp,
                "title": i.title,
                "explanation": i.explanation,
            }
            for i in issues
        ]
        if target_lang:
            try:
                tr_issues = translation_service.translate_issue_report(
                    recording_id=rec.id,
                    target_language=target_lang,
                    current_user=current_user,
                    db=db,
                )
                if isinstance(tr_issues.payload.get("issues"), list):
                    issue_items = tr_issues.payload["issues"]
            except HTTPException:
                pass
        sections.append(
            (
                "Issue & Quality Findings",
                "\n".join(
                    f"- [{str(it.get('severity', '')).upper()}] ({it.get('timestamp', '00:00')}) {it.get('title', '')}: {it.get('explanation', '')}"
                    for it in issue_items
                ),
            )
        )

    # 3. Transcript (in target_lang if requested)
    if include_transcript and transcript is not None and transcript.segments:
        segs = sorted(transcript.segments, key=lambda s: s.segment_index)
        tr_seg_map: dict[int, str] = {}
        if target_lang and target_lang != (transcript.detected_language or transcript.source_language):
            cached_tr = translation_service._get_cached_translation(db, "transcript", transcript.id, target_lang)
            if cached_tr is None and target_lang != transcript.target_language:
                translation_service.translate_transcript_for_recording(
                    recording_id=rec.id,
                    target_language=target_lang,
                    current_user=current_user,
                    db=db,
                )
                cached_tr = translation_service._get_cached_translation(db, "transcript", transcript.id, target_lang)
            if cached_tr:
                try:
                    parsed = json.loads(cached_tr.translated_payload_json)
                    tr_seg_map = {
                        int(s["segment_id"]): str(s.get("translated_text") or "")
                        for s in (parsed.get("segments") or [])
                        if "segment_id" in s
                    }
                except Exception:
                    tr_seg_map = {}
        tr_lines = []
        for s in segs:
            ts = summary_service.format_timestamp_mmss(s.start_time)
            txt = tr_seg_map.get(s.id) or (s.translated_text if target_lang == transcript.target_language else None) or s.original_text
            tr_lines.append(f"[{ts}] {s.speaker_label}: {txt}")
        sections.append(("Transcript", "\n".join(tr_lines)))

    title = f"MeetMind AI Report — {rec.title}"
    subtitle = f"Recording #{rec.id} | Language: {used_lang}"

    if fmt == "pdf":
        pdf_bytes = export_service.build_unicode_pdf(title=title, subtitle=subtitle, sections=sections)
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="meeting_report_{rec.id}_{used_lang}.pdf"'},
        )

    if fmt == "md":
        md_parts = [f"# {title}", f"*{subtitle}*", ""]
        for h, body in sections:
            md_parts.append(f"## {h}")
            md_parts.append(body)
            md_parts.append("")
        return Response(
            content="\n".join(md_parts),
            media_type="text/markdown; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="meeting_report_{rec.id}_{used_lang}.md"'},
        )

    txt_parts = [title, subtitle, "=" * 64, ""]
    for h, body in sections:
        txt_parts.append(h.upper())
        txt_parts.append("-" * 48)
        txt_parts.append(body)
        txt_parts.append("")
    return Response(
        content="\n".join(txt_parts),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="meeting_report_{rec.id}_{used_lang}.txt"'},
    )
