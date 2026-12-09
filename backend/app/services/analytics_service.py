"""Meeting analytics and moderation metrics computed strictly from real database records."""

from datetime import datetime, timezone
import json
from pydantic import BaseModel
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.dependencies import ensure_utc
from app.models.issue import MeetingIssue
from app.models.meeting import Meeting, MeetingChatMessage, MeetingParticipant
from app.models.recording import Recording, Transcript
from app.models.summary import MeetingSummary
from app.models.user import User
from app.services import summary_service


class ParticipantAttendanceItem(BaseModel):
    """Attendance details for a meeting participant."""

    user_id: int
    full_name: str
    role: str
    status: str
    joined_at: datetime | None = None
    left_at: datetime | None = None
    attended_seconds: int | None = None


class SpeakerTimeItem(BaseModel):
    """Speaking time computed from timestamped transcript segments."""

    speaker_label: str
    duration_seconds: float
    segment_count: int
    share_percent: float


class MeetingAnalyticsResponse(BaseModel):
    """Comprehensive meeting analytics and quality/moderation counts."""

    meeting_id: int
    meeting_code: str
    title: str
    status: str
    duration_seconds: float | None = None
    duration_formatted: str
    total_participants: int
    admitted_participants: int
    waiting_participants: int
    attendance: list[ParticipantAttendanceItem]
    speaking_time: list[SpeakerTimeItem]
    total_speaking_seconds: float
    chat_messages_count: int
    silence_gaps_count: int
    audio_quality_issues_count: int
    connection_issues_count: int
    transcription_failures_count: int
    repeated_discussion_count: int
    unresolved_questions_count: int
    moderation_alerts_count: int
    open_issues_count: int
    max_duration_minutes: int = 240
    exceeds_max_duration: bool = False


def compute_meeting_analytics(meeting: Meeting, db: Session) -> MeetingAnalyticsResponse:
    """Compute real meeting duration, attendance, speaking time, and moderation metrics."""
    now = datetime.now(timezone.utc)

    recordings = (
        db.query(Recording)
        .options(joinedload(Recording.transcript).joinedload(Transcript.segments))
        .filter(Recording.meeting_id == meeting.id)
        .order_by(Recording.created_at.desc())
        .all()
    )

    duration_seconds: float | None = None
    if meeting.started_at and meeting.ended_at:
        duration_seconds = round(
            max(0.0, (ensure_utc(meeting.ended_at) - ensure_utc(meeting.started_at)).total_seconds()),
            1,
        )
    elif meeting.started_at and meeting.status == "active":
        duration_seconds = round(
            max(0.0, (now - ensure_utc(meeting.started_at)).total_seconds()),
            1,
        )
    elif recordings:
        rec_durations = [r.duration_seconds for r in recordings if r.duration_seconds is not None]
        if rec_durations:
            duration_seconds = round(max(rec_durations), 1)

    part_rows = (
        db.query(MeetingParticipant, User)
        .join(User, MeetingParticipant.user_id == User.id)
        .filter(MeetingParticipant.meeting_id == meeting.id)
        .order_by(MeetingParticipant.created_at.asc())
        .all()
    )

    attendance: list[ParticipantAttendanceItem] = []
    admitted_count = 0
    waiting_count = 0
    for p, u in part_rows:
        if p.status == "admitted":
            admitted_count += 1
        elif p.status == "waiting":
            waiting_count += 1

        attended_sec: int | None = None
        if p.joined_at:
            end_ref = (
                ensure_utc(p.left_at)
                if p.left_at
                else (ensure_utc(meeting.ended_at) if meeting.ended_at else now)
            )
            attended_sec = max(0, int(round((end_ref - ensure_utc(p.joined_at)).total_seconds())))

        attendance.append(
            ParticipantAttendanceItem(
                user_id=u.id,
                full_name=u.full_name,
                role=p.role,
                status=p.status,
                joined_at=ensure_utc(p.joined_at) if p.joined_at else None,
                left_at=ensure_utc(p.left_at) if p.left_at else None,
                attended_seconds=attended_sec,
            )
        )

    # Speaking time aggregated from completed/available transcript segments
    speaker_totals: dict[str, dict] = {}
    total_speaking = 0.0
    for rec in recordings:
        tr = rec.transcript
        if not tr or not tr.segments:
            continue
        for seg in tr.segments:
            dur = max(0.0, float(seg.end_time or 0.0) - float(seg.start_time or 0.0))
            label = (seg.speaker_label or "Speaker").strip() or "Speaker"
            entry = speaker_totals.setdefault(label, {"duration": 0.0, "count": 0})
            entry["duration"] += dur
            entry["count"] += 1
            total_speaking += dur

    speaking_time = [
        SpeakerTimeItem(
            speaker_label=label,
            duration_seconds=round(vals["duration"], 1),
            segment_count=vals["count"],
            share_percent=round((vals["duration"] / total_speaking) * 100.0, 1) if total_speaking > 0 else 0.0,
        )
        for label, vals in sorted(speaker_totals.items(), key=lambda item: -item[1]["duration"])
    ]

    chat_count = (
        db.query(MeetingChatMessage)
        .filter(MeetingChatMessage.meeting_id == meeting.id)
        .count()
    )

    issues = db.query(MeetingIssue).filter(MeetingIssue.meeting_id == meeting.id).all()
    silence_gaps = sum(1 for i in issues if i.category == "missing_audio")
    audio_quality = sum(1 for i in issues if i.category == "low_audio_quality")
    connection_issues = sum(
        1
        for i in issues
        if i.category == "recording_interruption" or "connection" in (i.title or "").lower()
    )
    transcription_failures = sum(1 for i in issues if i.category == "transcription_failure")
    repeated_discussion = sum(1 for i in issues if i.category == "spam_repetition")
    moderation_alerts = sum(
        1
        for i in issues
        if i.category in {"inappropriate_language", "suspicious_pattern", "spam_repetition"}
    )
    open_issues = sum(1 for i in issues if i.status == "open")

    # Unresolved questions from linked summary or detected issues
    unresolved_count = sum(1 for i in issues if i.category == "unresolved_question")
    latest_summary = (
        db.query(MeetingSummary)
        .filter(MeetingSummary.meeting_id == meeting.id)
        .order_by(MeetingSummary.generated_at.desc())
        .first()
    )
    if latest_summary and latest_summary.unresolved_questions_json:
        try:
            parsed_q = json.loads(latest_summary.unresolved_questions_json)
            if isinstance(parsed_q, list):
                unresolved_count = max(unresolved_count, len(parsed_q))
        except json.JSONDecodeError:
            pass

    settings = get_settings()
    max_mins = max(1, int(settings.MAX_MEETING_DURATION_MINUTES or 240))
    exceeds_max = bool(duration_seconds is not None and duration_seconds > max_mins * 60)

    return MeetingAnalyticsResponse(
        meeting_id=meeting.id,
        meeting_code=meeting.meeting_code,
        title=meeting.title,
        status=meeting.status,
        duration_seconds=duration_seconds,
        duration_formatted=summary_service.format_timestamp_mmss(duration_seconds)
        if duration_seconds is not None
        else "00:00",
        total_participants=len(attendance),
        admitted_participants=admitted_count,
        waiting_participants=waiting_count,
        attendance=attendance,
        speaking_time=speaking_time,
        total_speaking_seconds=round(total_speaking, 1),
        chat_messages_count=chat_count,
        silence_gaps_count=silence_gaps,
        audio_quality_issues_count=audio_quality,
        connection_issues_count=connection_issues,
        transcription_failures_count=transcription_failures,
        repeated_discussion_count=repeated_discussion,
        unresolved_questions_count=unresolved_count,
        moderation_alerts_count=moderation_alerts,
        open_issues_count=open_issues,
        max_duration_minutes=max_mins,
        exceeds_max_duration=exceeds_max,
    )
