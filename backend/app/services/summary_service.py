"""Phase 5 AI meeting summary, minutes, decision detection, and action-item service."""

from datetime import datetime, timezone
import json
import logging

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload, object_session

from app.core.dependencies import ensure_utc
from app.models.meeting import Meeting, MeetingParticipant
from app.models.recording import Recording, Transcript
from app.models.summary import ActionItem, Decision, MeetingSummary
from app.models.translation import ContentTranslation
from app.models.user import User
from app.schemas.summary import (
    ActionItemRead,
    DecisionItem,
    DiscussionPointItem,
    MeetingSummaryRead,
)
from app.services import groq_service

logger = logging.getLogger("meetmind.summary")


def format_timestamp_mmss(seconds: float | None) -> str:
    """Format seconds as MM:SS or HH:MM:SS."""
    total = max(0, int(round(seconds or 0)))
    hrs, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hrs > 0:
        return f"{hrs:02d}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def is_user_authorized_for_meeting(meeting_id: int | None, user: User, db: Session) -> bool:
    """Check whether user is the host or an admitted participant of the meeting."""
    if meeting_id is None:
        return False
    meeting = db.query(Meeting).filter(Meeting.id == meeting_id).first()
    if meeting is None:
        return False
    if meeting.host_id == user.id:
        return True
    participant = (
        db.query(MeetingParticipant)
        .filter(
            MeetingParticipant.meeting_id == meeting_id,
            MeetingParticipant.user_id == user.id,
            MeetingParticipant.status == "admitted",
        )
        .first()
    )
    return participant is not None


def get_authorized_recording(recording_id: int, user: User, db: Session) -> Recording:
    """Fetch a recording if owned by the user or associated with an authorized meeting."""
    rec = (
        db.query(Recording)
        .options(joinedload(Recording.meeting))
        .filter(Recording.id == recording_id)
        .first()
    )
    if rec is None:
        raise HTTPException(status_code=404, detail="Recording not found.")
    if rec.user_id == user.id or is_user_authorized_for_meeting(rec.meeting_id, user, db):
        return rec
    raise HTTPException(status_code=403, detail="Not authorized to access this recording.")


def get_authorized_summary(summary_id: int, user: User, db: Session) -> MeetingSummary:
    """Fetch a meeting summary if user owns the recording/summary or joined the meeting."""
    summary = (
        db.query(MeetingSummary)
        .options(
            joinedload(MeetingSummary.recording),
            joinedload(MeetingSummary.meeting),
            joinedload(MeetingSummary.action_items),
        )
        .filter(MeetingSummary.id == summary_id)
        .first()
    )
    if summary is None:
        raise HTTPException(status_code=404, detail="Meeting summary not found.")
    if (
        summary.created_by_id == user.id
        or (summary.recording and summary.recording.user_id == user.id)
        or is_user_authorized_for_meeting(summary.meeting_id, user, db)
    ):
        return summary
    raise HTTPException(status_code=403, detail="Not authorized to access this summary.")


def get_authorized_task(task_id: int, user: User, db: Session) -> ActionItem:
    """Fetch an action item if user owns it, is assigned to it, or belongs to its meeting."""
    task = (
        db.query(ActionItem)
        .options(
            joinedload(ActionItem.meeting),
            joinedload(ActionItem.recording),
        )
        .filter(ActionItem.id == task_id)
        .first()
    )
    if task is None:
        raise HTTPException(status_code=404, detail="Action item not found.")
    if (
        task.owner_user_id == user.id
        or task.assignee_user_id == user.id
        or (task.recording and task.recording.user_id == user.id)
        or is_user_authorized_for_meeting(task.meeting_id, user, db)
    ):
        return task
    raise HTTPException(status_code=403, detail="Not authorized to access this action item.")


def authorized_meeting_ids_for_user(user: User, db: Session) -> list[int]:
    """Return all meeting IDs where the user is host or an admitted participant."""
    rows = (
        db.query(Meeting.id)
        .outerjoin(
            MeetingParticipant,
            (MeetingParticipant.meeting_id == Meeting.id)
            & (MeetingParticipant.user_id == user.id)
            & (MeetingParticipant.status == "admitted"),
        )
        .filter(or_(Meeting.host_id == user.id, MeetingParticipant.user_id == user.id))
        .distinct()
        .all()
    )
    return [row[0] for row in rows]


def _parse_json_list(raw: str | None) -> list:
    if not raw:
        return []
    try:
        parsed = json.loads(raw)
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def _parse_due_date(raw_due: str | None) -> datetime | None:
    if not raw_due or not isinstance(raw_due, str):
        return None
    cleaned = raw_due.strip()
    if not cleaned or cleaned.lower() in {"null", "none", "tbd", "n/a"}:
        return None
    try:
        if len(cleaned) == 10 and cleaned[4] == "-" and cleaned[7] == "-":
            dt = datetime.fromisoformat(cleaned)
            return dt.replace(hour=17, minute=0, second=0, tzinfo=timezone.utc)
        dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        return ensure_utc(dt)
    except ValueError:
        return None


def _resolve_assignee_user_id(
    assignee_name: str | None,
    meeting_id: int | None,
    owner_user: User,
    db: Session,
) -> int | None:
    if not assignee_name:
        return None
    needle = assignee_name.strip().lower()
    if not needle or needle.startswith("speaker "):
        return None

    candidates: list[User] = [owner_user]
    if meeting_id is not None:
        part_users = (
            db.query(User)
            .join(MeetingParticipant, MeetingParticipant.user_id == User.id)
            .filter(
                MeetingParticipant.meeting_id == meeting_id,
                MeetingParticipant.status == "admitted",
            )
            .all()
        )
        candidates.extend(part_users)

    seen_ids: set[int] = set()
    for candidate in candidates:
        if candidate.id in seen_ids:
            continue
        seen_ids.add(candidate.id)
        full = candidate.full_name.strip().lower()
        first = full.split()[0] if full.split() else ""
        if needle == full or (first and needle == first):
            return candidate.id
    return None


def serialize_action_item(item: ActionItem) -> ActionItemRead:
    """Serialize an ActionItem ORM row with overdue computation and context titles."""
    now = datetime.now(timezone.utc)
    due_utc = ensure_utc(item.due_date) if item.due_date else None
    is_overdue = bool(due_utc is not None and item.status != "completed" and due_utc < now)

    return ActionItemRead(
        id=item.id,
        summary_id=item.summary_id,
        meeting_id=item.meeting_id,
        recording_id=item.recording_id,
        owner_user_id=item.owner_user_id,
        assignee_user_id=item.assignee_user_id,
        assignee_name=item.assignee_name,
        title=item.title,
        description=item.description,
        priority=item.priority,
        status=item.status,
        due_date=due_utc,
        source_quote=item.source_quote,
        source_timestamp=item.source_timestamp,
        is_ai_generated=item.is_ai_generated,
        is_confirmed=item.is_confirmed,
        is_overdue=is_overdue,
        meeting_title=item.meeting.title if item.meeting else None,
        meeting_code=item.meeting.meeting_code if item.meeting else None,
        recording_title=item.recording.title if item.recording else None,
        completed_at=ensure_utc(item.completed_at) if item.completed_at else None,
        created_at=ensure_utc(item.created_at),
        updated_at=ensure_utc(item.updated_at),
    )


def serialize_summary(summary: MeetingSummary) -> MeetingSummaryRead:
    """Serialize a MeetingSummary ORM row with parsed structured JSON sections."""
    raw_points = _parse_json_list(summary.discussion_points_json)
    points: list[DiscussionPointItem] = []
    for item in raw_points:
        if isinstance(item, dict) and item.get("topic") and item.get("details"):
            points.append(
                DiscussionPointItem(
                    topic=str(item["topic"])[:250],
                    details=str(item["details"])[:3000],
                    speakers=[str(s) for s in (item.get("speakers") or []) if s],
                    timestamp=str(item["timestamp"])[:32] if item.get("timestamp") else None,
                )
            )

    raw_decisions = _parse_json_list(summary.decisions_json)
    decisions: list[DecisionItem] = []
    for item in raw_decisions:
        if isinstance(item, dict) and item.get("decision"):
            decisions.append(
                DecisionItem(
                    decision=str(item["decision"])[:1000],
                    context=str(item["context"])[:2000] if item.get("context") else None,
                    owner=str(item["owner"])[:120] if item.get("owner") else None,
                    timestamp=str(item["timestamp"])[:32] if item.get("timestamp") else None,
                )
            )

    unresolved = [str(q) for q in _parse_json_list(summary.unresolved_questions_json) if q]
    follow_up_agenda = [str(a) for a in _parse_json_list(getattr(summary, "follow_up_agenda_json", "[]")) if a]
    participants = [str(p) for p in _parse_json_list(summary.participants_json) if p]
    short_sum = (getattr(summary, "short_summary", None) or "").strip() or summary.executive_summary[:320]
    detailed_sum = (getattr(summary, "detailed_summary", None) or "").strip() or summary.executive_summary

    avail_langs: list[str] = [summary.language]
    sess = object_session(summary)
    if sess is not None:
        rows = (
            sess.query(ContentTranslation.target_language)
            .filter(
                ContentTranslation.entity_type == "summary",
                ContentTranslation.entity_id == summary.id,
            )
            .all()
        )
        for (lang_code,) in rows:
            if lang_code and lang_code not in avail_langs:
                avail_langs.append(lang_code)

    return MeetingSummaryRead(
        id=summary.id,
        recording_id=summary.recording_id,
        transcript_id=summary.transcript_id,
        meeting_id=summary.meeting_id,
        created_by_id=summary.created_by_id,
        title=summary.title,
        summary_format=summary.summary_format,
        language=summary.language,
        short_summary=short_sum,
        detailed_summary=detailed_sum,
        executive_summary=summary.executive_summary,
        meeting_minutes=summary.meeting_minutes,
        discussion_points=points,
        decisions=decisions,
        unresolved_questions=unresolved,
        follow_up_agenda=follow_up_agenda,
        participants=participants,
        model_name=summary.model_name,
        status=summary.status,
        error_message=summary.error_message,
        recording_title=summary.recording.title if summary.recording else None,
        meeting_code=summary.meeting.meeting_code if summary.meeting else None,
        meeting_title=summary.meeting.title if summary.meeting else None,
        action_items=[serialize_action_item(t) for t in (summary.action_items or [])],
        available_translations=avail_langs,
        generated_at=ensure_utc(summary.generated_at),
        created_at=ensure_utc(summary.created_at),
        updated_at=ensure_utc(summary.updated_at),
    )


def _normalize_discussion_points(raw_points: list) -> list[dict]:
    normalized: list[dict] = []
    for p in raw_points:
        if not isinstance(p, dict):
            continue
        topic = str(p.get("topic") or "").strip()
        details = str(p.get("details") or "").strip()
        if not topic or not details:
            continue
        speakers = [str(s).strip() for s in (p.get("speakers") or []) if str(s).strip()]
        ts = str(p.get("timestamp")).strip() if p.get("timestamp") else None
        if ts and ts.lower() in {"null", "none"}:
            ts = None
        normalized.append(
            {
                "topic": topic[:250],
                "details": details[:3000],
                "speakers": speakers,
                "timestamp": ts[:32] if ts else None,
            }
        )
    return normalized


def _normalize_decisions(raw_decisions: list) -> list[dict]:
    normalized: list[dict] = []
    for d in raw_decisions:
        if not isinstance(d, dict):
            continue
        decision = str(d.get("decision") or "").strip()
        if not decision:
            continue
        context = str(d.get("context") or "").strip() or None
        owner = str(d.get("owner") or "").strip() or None
        ts = str(d.get("timestamp")).strip() if d.get("timestamp") else None
        if ts and ts.lower() in {"null", "none"}:
            ts = None
        if context and context.lower() == "null":
            context = None
        if owner and owner.lower() == "null":
            owner = None
        normalized.append(
            {
                "decision": decision[:1000],
                "context": context[:2000] if context else None,
                "owner": owner[:120] if owner else None,
                "timestamp": ts[:32] if ts else None,
            }
        )
    return normalized


def sync_decisions_table(summary: MeetingSummary, decisions: list[dict], db: Session) -> None:
    """Keep normalized Decision table rows synchronized with a summary's decisions."""
    db.query(Decision).filter(Decision.summary_id == summary.id).delete()
    for d in decisions:
        text_val = str(d.get("decision") or "").strip()
        if not text_val:
            continue
        db.add(
            Decision(
                summary_id=summary.id,
                meeting_id=summary.meeting_id,
                decision_text=text_val[:1000],
                context=str(d.get("context")).strip()[:2000] if d.get("context") else None,
                owner_name=str(d.get("owner")).strip()[:120] if d.get("owner") else None,
                source_timestamp=str(d.get("timestamp")).strip()[:32] if d.get("timestamp") else None,
            )
        )


def generate_summary_for_recording(
    recording_id: int,
    current_user: User,
    db: Session,
    summary_format: str | None = None,
    language: str | None = None,
    replace_unconfirmed_tasks: bool = True,
) -> MeetingSummary:
    """Generate or regenerate AI summary, minutes, decisions, and action items for a recording."""
    rec = get_authorized_recording(recording_id, current_user, db)
    transcript = (
        db.query(Transcript)
        .options(joinedload(Transcript.segments))
        .filter(Transcript.recording_id == rec.id)
        .first()
    )
    if transcript is None or transcript.status != "completed":
        raise HTTPException(
            status_code=400,
            detail="Complete speech-to-text transcription before generating an AI summary.",
        )

    segments = sorted(transcript.segments, key=lambda s: s.segment_index)
    if not segments:
        raise HTTPException(
            status_code=400,
            detail="Transcript has no segments to analyze.",
        )

    chosen_format = summary_format or (
        current_user.preferences.summary_format if current_user.preferences else "medium"
    )
    if chosen_format not in {"short", "medium", "detailed"}:
        chosen_format = "medium"

    pref_summary_lang = (
        current_user.preferences.summary_output_language
        if current_user.preferences and current_user.preferences.summary_output_language != "auto"
        else None
    )
    chosen_language = (
        language
        or pref_summary_lang
        or transcript.target_language
        or (
            current_user.preferred_language
            if current_user.preferred_language and current_user.preferred_language != "en"
            else None
        )
        or transcript.detected_language
        or (transcript.source_language if transcript.source_language != "auto" else None)
        or (rec.meeting.language if rec.meeting and rec.meeting.language else None)
        or current_user.preferred_language
        or "en"
    )

    use_translated = bool(
        transcript.target_language
        and chosen_language == transcript.target_language
        and any(seg.translated_text for seg in segments)
    )

    transcript_lines: list[str] = []
    speaker_names: list[str] = []
    for seg in segments:
        text = (seg.translated_text if use_translated and seg.translated_text else seg.original_text).strip()
        if not text:
            continue
        ts = format_timestamp_mmss(seg.start_time)
        transcript_lines.append(f"[{ts}] {seg.speaker_label}: {text}")
        if seg.speaker_label and seg.speaker_label not in speaker_names:
            speaker_names.append(seg.speaker_label)

    # Combine speaker labels with known admitted meeting participants
    participants = list(speaker_names)
    if rec.meeting_id is not None:
        admitted_users = (
            db.query(User.full_name)
            .join(MeetingParticipant, MeetingParticipant.user_id == User.id)
            .filter(
                MeetingParticipant.meeting_id == rec.meeting_id,
                MeetingParticipant.status == "admitted",
            )
            .all()
        )
        for (full_name,) in admitted_users:
            if full_name and full_name not in participants:
                participants.append(full_name)

    meeting_title = rec.meeting.title if rec.meeting else rec.title
    ref_dt = rec.started_at or rec.created_at or datetime.now(timezone.utc)
    reference_date = ensure_utc(ref_dt).date().isoformat()

    try:
        analysis = groq_service.analyze_meeting_transcript(
            transcript_lines=transcript_lines,
            meeting_title=meeting_title,
            participants=participants,
            summary_format=chosen_format,
            language=chosen_language,
            reference_date=reference_date,
        )
    except groq_service.GroqConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI summary generation failed: {exc}") from exc

    exec_summary = analysis.get("executive_summary") or "No executive summary generated."
    short_summary = (analysis.get("short_summary") or "").strip() or exec_summary[:320]
    detailed_summary = (analysis.get("detailed_summary") or "").strip() or exec_summary
    minutes = analysis.get("meeting_minutes") or exec_summary
    points = _normalize_discussion_points(analysis.get("discussion_points") or [])
    decisions = _normalize_decisions(analysis.get("decisions") or [])
    unresolved = [
        str(q).strip()
        for q in (analysis.get("unresolved_questions") or [])
        if str(q).strip() and str(q).strip().lower() != "null"
    ]
    follow_up_agenda = [
        str(a).strip()
        for a in (analysis.get("follow_up_agenda") or [])
        if str(a).strip() and str(a).strip().lower() != "null"
    ]

    summary = db.query(MeetingSummary).filter(MeetingSummary.recording_id == rec.id).first()
    now = datetime.now(timezone.utc)
    if summary is None:
        summary = MeetingSummary(
            recording_id=rec.id,
            transcript_id=transcript.id,
            meeting_id=rec.meeting_id,
            created_by_id=current_user.id,
            title=meeting_title,
            summary_format=chosen_format,
            language=chosen_language,
            short_summary=short_summary,
            detailed_summary=detailed_summary,
            executive_summary=exec_summary,
            meeting_minutes=minutes,
            discussion_points_json=json.dumps(points, ensure_ascii=False),
            decisions_json=json.dumps(decisions, ensure_ascii=False),
            unresolved_questions_json=json.dumps(unresolved, ensure_ascii=False),
            follow_up_agenda_json=json.dumps(follow_up_agenda, ensure_ascii=False),
            participants_json=json.dumps(participants, ensure_ascii=False),
            model_name=analysis.get("model"),
            status="completed",
            error_message=None,
            generated_at=now,
        )
        db.add(summary)
        db.flush()
    else:
        summary.transcript_id = transcript.id
        summary.meeting_id = rec.meeting_id
        summary.title = meeting_title
        summary.summary_format = chosen_format
        summary.language = chosen_language
        summary.short_summary = short_summary
        summary.detailed_summary = detailed_summary
        summary.executive_summary = exec_summary
        summary.meeting_minutes = minutes
        summary.discussion_points_json = json.dumps(points, ensure_ascii=False)
        summary.decisions_json = json.dumps(decisions, ensure_ascii=False)
        summary.unresolved_questions_json = json.dumps(unresolved, ensure_ascii=False)
        summary.follow_up_agenda_json = json.dumps(follow_up_agenda, ensure_ascii=False)
        summary.participants_json = json.dumps(participants, ensure_ascii=False)
        summary.model_name = analysis.get("model")
        summary.status = "completed"
        summary.error_message = None
        summary.generated_at = now

        if replace_unconfirmed_tasks:
            db.query(ActionItem).filter(
                ActionItem.summary_id == summary.id,
                ActionItem.is_ai_generated.is_(True),
                ActionItem.is_confirmed.is_(False),
            ).delete()

    sync_decisions_table(summary, decisions, db)

    for raw_task in analysis.get("action_items") or []:
        if not isinstance(raw_task, dict):
            continue
        task_title = str(raw_task.get("title") or "").strip()
        if len(task_title) < 2:
            continue
        assignee_name = str(raw_task.get("assignee_name") or "").strip() or None
        if assignee_name and assignee_name.lower() in {"null", "none", "unassigned"}:
            assignee_name = None

        priority = str(raw_task.get("priority") or "medium").strip().lower()
        if priority not in {"low", "medium", "high"}:
            priority = "medium"

        desc = str(raw_task.get("description") or "").strip() or None
        if desc and desc.lower() == "null":
            desc = None
        quote = str(raw_task.get("source_quote") or "").strip() or None
        if quote and quote.lower() == "null":
            quote = None
        src_ts = str(raw_task.get("source_timestamp") or "").strip() or None
        if src_ts and src_ts.lower() in {"null", "none"}:
            src_ts = None

        assignee_user_id = _resolve_assignee_user_id(assignee_name, rec.meeting_id, current_user, db)

        action_item = ActionItem(
            summary_id=summary.id,
            meeting_id=rec.meeting_id,
            recording_id=rec.id,
            owner_user_id=current_user.id,
            assignee_user_id=assignee_user_id,
            assignee_name=assignee_name,
            title=task_title[:250],
            description=desc[:3000] if desc else None,
            priority=priority,
            status="pending",
            due_date=_parse_due_date(raw_task.get("due_date")),
            source_quote=quote[:1000] if quote else None,
            source_timestamp=src_ts[:32] if src_ts else None,
            is_ai_generated=True,
            is_confirmed=False,
        )
        db.add(action_item)
        db.flush()
        from app.services import reminder_service

        reminder_service.log_task_event(
            db,
            action_item_id=action_item.id,
            actor_user_id=current_user.id,
            event_type="extracted",
            new_value=action_item.title,
            note=f"Extracted from AI summary of {meeting_title}",
        )
        if assignee_user_id and assignee_user_id != current_user.id:
            reminder_service.create_in_app_notification(
                db=db,
                user_id=assignee_user_id,
                category="assignment",
                severity="info",
                title=f"Action Item Assigned: {action_item.title}",
                message=f'{current_user.full_name} generated a meeting summary assigning "{action_item.title}" to you.',
                link_url="/tasks",
                related_task_id=action_item.id,
                related_meeting_id=rec.meeting_id,
            )

    if rec.meeting_id is not None:
        from app.services import reminder_service

        admitted_ids = [
            row[0]
            for row in db.query(MeetingParticipant.user_id)
            .filter(
                MeetingParticipant.meeting_id == rec.meeting_id,
                MeetingParticipant.status == "admitted",
            )
            .all()
        ]
        for uid in set(admitted_ids):
            if uid != current_user.id:
                reminder_service.create_in_app_notification(
                    db=db,
                    user_id=uid,
                    category="meeting_followup",
                    severity="info",
                    title=f"Meeting Follow-up Ready: {meeting_title}",
                    message=(
                        f"{current_user.full_name} generated the AI summary, decisions, "
                        f"and action items for {meeting_title}."
                    ),
                    link_url=f"/summaries/{rec.id}",
                    related_meeting_id=rec.meeting_id,
                )

    db.commit()

    from app.services import rag_service

    rag_service.safe_sync_summary(summary.id, db)
    return (
        db.query(MeetingSummary)
        .options(
            joinedload(MeetingSummary.recording),
            joinedload(MeetingSummary.meeting),
            joinedload(MeetingSummary.action_items).joinedload(ActionItem.meeting),
            joinedload(MeetingSummary.action_items).joinedload(ActionItem.recording),
        )
        .filter(MeetingSummary.id == summary.id)
        .first()
    )


def format_summary_export(summary: MeetingSummaryRead, fmt: str) -> tuple[str, str, str]:
    """Render a summary report into txt, md, or json format."""
    if fmt == "json":
        return (
            summary.model_dump_json(indent=2),
            "application/json",
            f"meeting_summary_{summary.id}.json",
        )

    lines: list[str] = []
    if fmt == "md":
        lines.append(f"# {summary.title}")
        lines.append(
            f"**Format:** {summary.summary_format.title()} | **Language:** {summary.language} | "
            f"**Generated:** {summary.generated_at.strftime('%Y-%m-%d %H:%M UTC')}"
        )
        if summary.participants:
            lines.append(f"**Participants:** {', '.join(summary.participants)}")
        lines.append("")
        lines.append("## Executive Summary")
        lines.append(summary.executive_summary)
        lines.append("")
        lines.append("## Meeting Minutes")
        lines.append(summary.meeting_minutes)
        lines.append("")
        if summary.discussion_points:
            lines.append("## Important Discussion Points")
            for p in summary.discussion_points:
                ts = f" `[{p.timestamp}]`" if p.timestamp else ""
                spk = f" _({', '.join(p.speakers)})_" if p.speakers else ""
                lines.append(f"- **{p.topic}**{ts}{spk}: {p.details}")
            lines.append("")
        if summary.decisions:
            lines.append("## Key Decisions")
            for d in summary.decisions:
                meta = [x for x in [d.owner, d.timestamp] if x]
                meta_str = f" ({' · '.join(meta)})" if meta else ""
                lines.append(f"- **{d.decision}**{meta_str}")
                if d.context:
                    lines.append(f"  - Context: {d.context}")
            lines.append("")
        if summary.action_items:
            lines.append("## Action Items")
            for t in summary.action_items:
                due = t.due_date.strftime("%Y-%m-%d") if t.due_date else "No deadline"
                who = t.assignee_name or "Unassigned"
                lines.append(
                    f"- [{ 'x' if t.status == 'completed' else ' ' }] **{t.title}** "
                    f"— Assignee: {who} | Due: {due} | Priority: {t.priority}"
                )
            lines.append("")
        if summary.follow_up_agenda:
            lines.append("## Follow-up Agenda")
            for item in summary.follow_up_agenda:
                lines.append(f"- {item}")
        return "\n".join(lines), "text/markdown", f"meeting_summary_{summary.id}.md"

    # Plain text (.txt)
    lines.append(f"MEETMIND AI — MEETING SUMMARY & MINUTES")
    lines.append(f"Title: {summary.title}")
    lines.append(f"Format: {summary.summary_format.upper()} | Language: {summary.language}")
    if summary.participants:
        lines.append(f"Participants: {', '.join(summary.participants)}")
    lines.append("=" * 64)
    lines.append("")
    lines.append("EXECUTIVE SUMMARY")
    lines.append("-" * 64)
    lines.append(summary.executive_summary)
    lines.append("")
    lines.append("MEETING MINUTES")
    lines.append("-" * 64)
    lines.append(summary.meeting_minutes)
    lines.append("")
    if summary.discussion_points:
        lines.append("IMPORTANT DISCUSSION POINTS")
        lines.append("-" * 64)
        for idx, p in enumerate(summary.discussion_points, start=1):
            ts = f"[{p.timestamp}] " if p.timestamp else ""
            lines.append(f"{idx}. {ts}{p.topic}: {p.details}")
        lines.append("")
    if summary.decisions:
        lines.append("DETECTED DECISIONS")
        lines.append("-" * 64)
        for idx, d in enumerate(summary.decisions, start=1):
            owner = f" (Owner: {d.owner})" if d.owner else ""
            lines.append(f"{idx}. {d.decision}{owner}")
            if d.context:
                lines.append(f"   Context: {d.context}")
        lines.append("")
    if summary.action_items:
        lines.append("ACTION ITEMS & DEADLINES")
        lines.append("-" * 64)
        for idx, t in enumerate(summary.action_items, start=1):
            due = t.due_date.strftime("%Y-%m-%d") if t.due_date else "No deadline"
            who = t.assignee_name or "Unassigned"
            lines.append(
                f"{idx}. [{t.status.upper()}] {t.title} | Assignee: {who} | Due: {due} | Priority: {t.priority}"
            )
        lines.append("")
    if summary.follow_up_agenda:
        lines.append("FOLLOW-UP AGENDA")
        lines.append("-" * 64)
        for idx, item in enumerate(summary.follow_up_agenda, start=1):
            lines.append(f"{idx}. {item}")
    return "\n".join(lines), "text/plain", f"meeting_summary_{summary.id}.txt"
