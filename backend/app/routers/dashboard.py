"""Protected dashboard overview endpoint backed by SQLite."""

from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import ensure_utc, get_current_user
from app.database.connection import get_db
from app.models.meeting import Meeting, MeetingParticipant
from app.models.notification import InAppNotification
from app.models.recording import Recording
from app.models.summary import ActionItem, MeetingSummary
from app.models.user import User, UserSession
from app.schemas.auth import UserRead
from app.services import issue_service, summary_service

router = APIRouter(prefix="/api/dashboard", tags=["Dashboard"])


@router.get("/overview")
def get_dashboard_overview(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """Return authenticated user dashboard overview and real database counts."""
    active_sessions_count = (
        db.query(UserSession)
        .filter(UserSession.user_id == current_user.id, UserSession.is_revoked.is_(False))
        .count()
    )

    user_meetings = (
        db.query(Meeting)
        .outerjoin(
            MeetingParticipant,
            (MeetingParticipant.meeting_id == Meeting.id)
            & (MeetingParticipant.user_id == current_user.id),
        )
        .filter(
            or_(
                Meeting.host_id == current_user.id,
                MeetingParticipant.user_id == current_user.id,
            )
        )
        .distinct()
        .order_by(Meeting.created_at.desc())
        .all()
    )

    total_meetings = len(user_meetings)
    upcoming_meetings = sum(1 for m in user_meetings if m.status in ("scheduled", "active"))
    completed_meetings = sum(1 for m in user_meetings if m.status == "completed")

    recent_meetings = [
        {
            "id": m.id,
            "meeting_code": m.meeting_code,
            "title": m.title,
            "status": m.status,
            "scheduled_at": ensure_utc(m.scheduled_at).isoformat() if m.scheduled_at else None,
            "created_at": ensure_utc(m.created_at).isoformat(),
        }
        for m in user_meetings[:5]
    ]

    meeting_ids = summary_service.authorized_meeting_ids_for_user(current_user, db)

    user_tasks = (
        db.query(ActionItem)
        .options(joinedload(ActionItem.meeting), joinedload(ActionItem.recording))
        .outerjoin(Recording, ActionItem.recording_id == Recording.id)
        .filter(
            or_(
                ActionItem.owner_user_id == current_user.id,
                ActionItem.assignee_user_id == current_user.id,
                Recording.user_id == current_user.id,
                ActionItem.meeting_id.in_(meeting_ids) if meeting_ids else False,
            )
        )
        .distinct()
        .all()
    )

    pending_tasks = sum(1 for t in user_tasks if t.status != "completed")
    completed_tasks = sum(1 for t in user_tasks if t.status == "completed")
    total_tasks_count = len(user_tasks)
    task_completion_rate = (
        round((completed_tasks / total_tasks_count) * 100.0, 1) if total_tasks_count > 0 else 0.0
    )

    now = datetime.now(timezone.utc)
    overdue_tasks_count = sum(
        1 for t in user_tasks if t.status != "completed" and t.due_date is not None and ensure_utc(t.due_date) < now
    )
    unread_notifications_count = (
        db.query(InAppNotification)
        .filter(InAppNotification.user_id == current_user.id, InAppNotification.is_read.is_(False))
        .count()
    )
    tasks_with_deadlines = sorted(
        [t for t in user_tasks if t.status != "completed" and t.due_date is not None],
        key=lambda t: ensure_utc(t.due_date),
    )
    upcoming_reminders_list = [
        {
            "id": t.id,
            "title": t.title,
            "assignee_name": t.assignee_name,
            "priority": t.priority,
            "status": t.status,
            "due_date": ensure_utc(t.due_date).isoformat() if t.due_date else None,
            "is_overdue": ensure_utc(t.due_date) < now if t.due_date else False,
            "meeting_title": t.meeting.title if t.meeting else None,
        }
        for t in tasks_with_deadlines[:5]
    ]

    # Real 7-day meeting and task completion activity counts
    today = datetime.now(timezone.utc).date()
    day_meeting_counts: dict[str, int] = {}
    for m in user_meetings:
        ref_dt = m.started_at or m.scheduled_at or m.created_at
        day_key = ensure_utc(ref_dt).date().isoformat()
        day_meeting_counts[day_key] = day_meeting_counts.get(day_key, 0) + 1

    day_task_counts: dict[str, int] = {}
    for t in user_tasks:
        if t.status == "completed" and t.completed_at is not None:
            day_key = ensure_utc(t.completed_at).date().isoformat()
            day_task_counts[day_key] = day_task_counts.get(day_key, 0) + 1

    activity_series = [
        {
            "date": (today - timedelta(days=offset)).isoformat(),
            "label": (today - timedelta(days=offset)).strftime("%a"),
            "meetings": day_meeting_counts.get((today - timedelta(days=offset)).isoformat(), 0),
            "tasks_completed": day_task_counts.get((today - timedelta(days=offset)).isoformat(), 0),
        }
        for offset in range(6, -1, -1)
    ]

    total_recordings = (
        db.query(Recording)
        .filter(Recording.user_id == current_user.id, Recording.status != "failed")
        .count()
    )

    user_summaries = (
        db.query(MeetingSummary)
        .options(joinedload(MeetingSummary.action_items))
        .outerjoin(Recording, MeetingSummary.recording_id == Recording.id)
        .filter(
            or_(
                MeetingSummary.created_by_id == current_user.id,
                Recording.user_id == current_user.id,
                MeetingSummary.meeting_id.in_(meeting_ids) if meeting_ids else False,
            )
        )
        .distinct()
        .order_by(MeetingSummary.generated_at.desc())
        .all()
    )
    total_summaries = len(user_summaries)
    issue_alerts = issue_service.get_dashboard_issue_alerts(current_user, db)
    recent_summaries = [
        {
            "id": s.id,
            "recording_id": s.recording_id,
            "meeting_id": s.meeting_id,
            "title": s.title,
            "summary_format": s.summary_format,
            "language": s.language,
            "executive_summary": s.executive_summary[:220],
            "action_items_count": len(s.action_items or []),
            "generated_at": ensure_utc(s.generated_at).isoformat(),
        }
        for s in user_summaries[:5]
    ]

    return {
        "user": UserRead.model_validate(current_user),
        "stats": {
            "total_meetings": total_meetings,
            "upcoming_meetings": upcoming_meetings,
            "completed_meetings": completed_meetings,
            "pending_tasks": pending_tasks,
            "completed_tasks": completed_tasks,
            "overdue_tasks": overdue_tasks_count,
            "task_completion_rate": task_completion_rate,
            "unread_notifications": unread_notifications_count,
            "open_issues": issue_alerts.total_open,
            "high_severity_issues": issue_alerts.high_severity_open,
            "upcoming_reminders": len(tasks_with_deadlines),
            "total_recordings": total_recordings,
            "total_summaries": total_summaries,
            "active_sessions": active_sessions_count,
        },
        "recent_meetings": recent_meetings,
        "recent_summaries": recent_summaries,
        "upcoming_reminders": upcoming_reminders_list,
        "issue_alerts": issue_alerts.recent_alerts,
        "activity_series": activity_series,
        "phase_info": {
            "current_phase": 5,
            "completed_modules": [
                "Authentication & JWT Sessions",
                "User Profile & Avatar Upload",
                "Multilingual Preferences",
                "Dashboard Shell",
                "Meeting Management & WebRTC Video Conferencing",
                "Consent-Based Recording & Speech-to-Text Transcription",
                "AI Summaries, Meeting Minutes, Decisions & Action Items",
            ],
            "next_phase": "Phase 6: Semantic Search & AI Chatbot (RAG)",
        },
    }
