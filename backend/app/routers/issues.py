"""REST endpoints for Phase 8 intelligent meeting issue & quality detection."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import get_current_user
from app.core.languages import validate_supported_language
from app.database.connection import get_db
from app.models.issue import MeetingIssue
from app.models.meeting import Meeting
from app.models.recording import Recording
from app.models.user import User
from app.schemas.issue import (
    AnalyzeIssuesRequest,
    IssueAlertsSummaryResponse,
    IssueReportResponse,
    IssueUpdateRequest,
    MeetingIssueRead,
    RealtimeIssueCheckRequest,
)
from app.schemas.meeting import validate_meeting_code_format
from app.services import export_service, issue_service, summary_service, translation_service
from app.websocket.signaling import room_manager

router = APIRouter(prefix="/api/issues", tags=["Issue & Content Detection"])


@router.get("", response_model=list[MeetingIssueRead])
def list_issues(
    recording_id: int | None = Query(default=None),
    meeting_id: int | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(open|dismissed|resolved)$"),
    severity: str | None = Query(default=None, pattern="^(low|medium|high|critical)$"),
    category: str | None = Query(default=None),
    search: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[MeetingIssueRead]:
    """List authorized detected meeting issues with filtering."""
    meeting_ids = summary_service.authorized_meeting_ids_for_user(current_user, db)
    query = (
        db.query(MeetingIssue)
        .options(
            joinedload(MeetingIssue.meeting),
            joinedload(MeetingIssue.recording),
            joinedload(MeetingIssue.segment),
            joinedload(MeetingIssue.resolved_by),
        )
        .outerjoin(Recording, MeetingIssue.recording_id == Recording.id)
        .filter(
            or_(
                MeetingIssue.created_by_id == current_user.id,
                Recording.user_id == current_user.id,
                MeetingIssue.meeting_id.in_(meeting_ids) if meeting_ids else False,
            )
        )
    )

    if recording_id is not None:
        query = query.filter(MeetingIssue.recording_id == recording_id)
    if meeting_id is not None:
        query = query.filter(MeetingIssue.meeting_id == meeting_id)
    if status_filter:
        query = query.filter(MeetingIssue.status == status_filter)
    if severity:
        query = query.filter(MeetingIssue.severity == severity)
    if category:
        query = query.filter(MeetingIssue.category == category)
    if search and search.strip():
        needle = f"%{search.strip()}%"
        query = query.filter(
            or_(
                MeetingIssue.title.ilike(needle),
                MeetingIssue.explanation.ilike(needle),
                MeetingIssue.evidence_quote.ilike(needle),
                MeetingIssue.speaker_label.ilike(needle),
            )
        )

    rows = (
        query.distinct()
        .order_by(MeetingIssue.status != "open", MeetingIssue.created_at.desc(), MeetingIssue.id.desc())
        .limit(200)
        .all()
    )
    return [issue_service.serialize_issue(r) for r in rows]


@router.get("/summary", response_model=IssueAlertsSummaryResponse)
def get_issue_alerts_summary(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IssueAlertsSummaryResponse:
    """Get open meeting issue counts and top alerts for Dashboard display."""
    return issue_service.get_dashboard_issue_alerts(current_user, db)


@router.get("/recordings/{recording_id}/report", response_model=IssueReportResponse)
def get_recording_issue_report(
    recording_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IssueReportResponse:
    """Get the meeting issue report for an authorized recording."""
    return issue_service.build_issue_report(recording_id=recording_id, current_user=current_user, db=db)


@router.post("/recordings/{recording_id}/analyze", response_model=IssueReportResponse)
def analyze_recording_issues(
    recording_id: int,
    payload: AnalyzeIssuesRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> IssueReportResponse:
    """Run technical, rule-based, and AI issue detection on an authorized recording."""
    return issue_service.analyze_recording_issues(
        recording_id=recording_id,
        current_user=current_user,
        db=db,
        sensitivity=payload.sensitivity,
        custom_terms=payload.custom_terms,
        preserve_reviewed=payload.preserve_reviewed,
    )


@router.get("/recordings/{recording_id}/export")
def export_issue_report(
    recording_id: int,
    fmt: str = Query(default="md", pattern="^(txt|md|json|pdf)$"),
    lang: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Download a recording's meeting issue report as PDF, MD, TXT, or JSON."""
    report = issue_service.build_issue_report(recording_id=recording_id, current_user=current_user, db=db)
    target_lang = None
    if lang:
        try:
            target_lang = validate_supported_language(lang, allow_auto=False)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    if target_lang and report.issues:
        tr = translation_service.translate_issue_report(
            recording_id=recording_id,
            target_language=target_lang,
            current_user=current_user,
            db=db,
        )
        tr_by_id = {
            int(item["id"]): item
            for item in (tr.payload.get("issues") or [])
            if isinstance(item, dict) and item.get("id") is not None
        }
        for issue in report.issues:
            overlay = tr_by_id.get(issue.id)
            if overlay:
                issue.title = str(overlay.get("title") or issue.title)
                issue.explanation = str(overlay.get("explanation") or issue.explanation)
                if overlay.get("evidence_quote"):
                    issue.evidence_quote = str(overlay["evidence_quote"])
                if overlay.get("resolution_note") is not None:
                    issue.resolution_note = str(overlay["resolution_note"]) or issue.resolution_note

    if fmt == "pdf":
        lines = [
            f"[{i.severity.upper()}] ({i.timestamp or '00:00'} · {i.category} · {i.status}) {i.title}\n"
            f"  Explanation: {i.explanation}\n"
            + (f"  Quote: {i.evidence_quote}\n" if i.evidence_quote else "")
            for i in report.issues
        ]
        pdf_bytes = export_service.build_unicode_pdf(
            title=f"Issue Report — {report.recording_title}",
            subtitle=f"Language: {target_lang or current_user.preferred_language} | Open: {report.open_count} | Total: {report.total_count}",
            sections=[("Detected Issues & Quality Findings", "\n".join(lines) or "No issues recorded.")],
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": f'attachment; filename="meeting_issues_{recording_id}.pdf"'},
        )

    content, media_type, filename = issue_service.format_issue_report_export(report, fmt)
    return Response(
        content=content,
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.patch("/{issue_id}", response_model=MeetingIssueRead)
def update_issue_status(
    issue_id: int,
    payload: IssueUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingIssueRead:
    """Dismiss a false positive, mark an issue resolved, or reopen an issue."""
    issue = issue_service.get_authorized_issue(issue_id, current_user, db)
    issue.status = payload.status
    if "resolution_note" in payload.model_fields_set:
        issue.resolution_note = payload.resolution_note
    if payload.status in {"resolved", "dismissed"}:
        issue.resolved_by_id = current_user.id
        issue.resolved_at = datetime.now(timezone.utc)
    else:
        issue.resolved_by_id = None
        issue.resolved_at = None

    db.commit()
    refreshed = issue_service.get_authorized_issue(issue_id, current_user, db)
    return issue_service.serialize_issue(refreshed)


@router.delete("/{issue_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_issue(
    issue_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete a detected issue (owner or host only)."""
    issue = issue_service.get_authorized_issue(issue_id, current_user, db)
    is_rec_owner = bool(issue.recording and issue.recording.user_id == current_user.id)
    is_host = bool(issue.meeting and issue.meeting.host_id == current_user.id)
    if issue.created_by_id != current_user.id and not is_rec_owner and not is_host:
        raise HTTPException(status_code=403, detail="Only the issue creator, recording owner, or host can delete it.")
    db.delete(issue)
    db.commit()


@router.post("/meetings/{meeting_code}/realtime-check", response_model=list[MeetingIssueRead])
async def realtime_issue_check(
    meeting_code: str,
    payload: RealtimeIssueCheckRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[MeetingIssueRead]:
    """Non-blocking real-time check for live meeting speech/chat; broadcasts high-priority alerts."""
    try:
        normalized = validate_meeting_code_format(meeting_code)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    meeting = db.query(Meeting).filter(Meeting.meeting_code == normalized).first()
    if meeting is None:
        raise HTTPException(status_code=404, detail="Meeting not found.")
    if not summary_service.is_user_authorized_for_meeting(meeting.id, current_user, db):
        raise HTTPException(status_code=403, detail="Not authorized to monitor this meeting.")

    alerts = issue_service.check_realtime_meeting_utterance(
        meeting=meeting,
        text=payload.text,
        speaker_label=payload.speaker_label,
        timestamp=payload.timestamp,
        current_user=current_user,
        db=db,
        sensitivity=payload.sensitivity,
    )
    if alerts:
        await room_manager.broadcast_admitted(
            meeting.meeting_code,
            {
                "type": "issue_alert",
                "alerts": [a.model_dump(mode="json") for a in alerts],
            },
        )
    return alerts
