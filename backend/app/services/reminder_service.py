"""Phase 7 smart task reminders, task activity history, transcript extraction, and notifications."""

from datetime import datetime, timedelta, timezone
import logging

from fastapi import HTTPException
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import ensure_utc
from app.models.meeting import MeetingParticipant
from app.models.notification import InAppNotification, Reminder, TaskActivityLog, TaskReminderLog
from app.models.recording import Recording, Transcript
from app.models.summary import ActionItem
from app.models.user import User, UserPreference
from app.schemas.notification import ReminderScanResponse, TaskActivityRead, TaskStatsResponse
from app.services import email_service, groq_service, summary_service

logger = logging.getLogger("meetmind.reminders")


def log_task_event(
    db: Session,
    action_item_id: int,
    actor_user_id: int | None,
    event_type: str,
    old_value: str | None = None,
    new_value: str | None = None,
    note: str | None = None,
) -> TaskActivityLog:
    """Append an immutable activity history record for an action item."""
    entry = TaskActivityLog(
        action_item_id=action_item_id,
        actor_user_id=actor_user_id,
        event_type=event_type,
        old_value=old_value[:255] if old_value else None,
        new_value=new_value[:255] if new_value else None,
        note=note,
    )
    db.add(entry)
    return entry


def create_in_app_notification(
    db: Session,
    user_id: int,
    category: str,
    title: str,
    message: str,
    severity: str = "info",
    link_url: str | None = None,
    related_task_id: int | None = None,
    related_meeting_id: int | None = None,
) -> InAppNotification:
    """Create a persistent in-app notification for a user."""
    notif = InAppNotification(
        user_id=user_id,
        category=category,
        severity=severity,
        title=title[:200],
        message=message,
        link_url=link_url,
        related_task_id=related_task_id,
        related_meeting_id=related_meeting_id,
    )
    db.add(notif)
    return notif


def get_task_history(task_id: int, db: Session) -> list[TaskActivityRead]:
    """Return ordered activity history for a single action item."""
    rows = (
        db.query(TaskActivityLog)
        .options(joinedload(TaskActivityLog.actor))
        .filter(TaskActivityLog.action_item_id == task_id)
        .order_by(TaskActivityLog.created_at.desc(), TaskActivityLog.id.desc())
        .all()
    )
    return [
        TaskActivityRead(
            id=row.id,
            action_item_id=row.action_item_id,
            actor_user_id=row.actor_user_id,
            actor_name=row.actor.full_name if row.actor else "System",
            event_type=row.event_type,
            old_value=row.old_value,
            new_value=row.new_value,
            note=row.note,
            created_at=ensure_utc(row.created_at),
        )
        for row in rows
    ]


def scan_and_dispatch_reminders(
    db: Session,
    target_user_id: int | None = None,
) -> ReminderScanResponse:
    """
    Scan open action items for upcoming deadlines and overdue tasks.
    Dispatches in-app notifications (and optional SMTP emails) while strictly preventing duplicates.
    """
    now = datetime.now(timezone.utc)
    query = (
        db.query(ActionItem)
        .options(joinedload(ActionItem.meeting))
        .filter(ActionItem.status != "completed", ActionItem.due_date.is_not(None))
    )
    if target_user_id is not None:
        query = query.filter(
            or_(
                ActionItem.assignee_user_id == target_user_id,
                ActionItem.owner_user_id == target_user_id,
            )
        )

    tasks = query.all()
    upcoming_sent = 0
    overdue_sent = 0
    emails_sent = 0

    for task in tasks:
        if task.due_date is None:
            continue
        recipient_id = task.assignee_user_id or task.owner_user_id
        if target_user_id is not None and recipient_id != target_user_id:
            # If user requested scan for themselves and owns an unassigned or self-assigned task
            if task.owner_user_id == target_user_id and task.assignee_user_id is None:
                recipient_id = target_user_id
            else:
                continue

        user = (
            db.query(User)
            .options(joinedload(User.preferences))
            .filter(User.id == recipient_id, User.is_active.is_(True))
            .first()
        )
        if user is None:
            continue

        prefs: UserPreference | None = user.preferences
        if prefs is not None and not prefs.reminder_notifications:
            continue

        lead_hours = prefs.reminder_lead_hours if prefs and prefs.reminder_lead_hours else 24
        due_utc = ensure_utc(task.due_date)
        delta_hours = (due_utc - now).total_seconds() / 3600.0

        reminder_type: str | None = None
        window_key: str | None = None
        severity = "info"
        meeting_ctx = f" ({task.meeting.title})" if task.meeting else ""

        if delta_hours < 0:
            reminder_type = "overdue"
            window_key = f"overdue:{now.date().isoformat()}"
            severity = "critical"
            title = f"Overdue Task: {task.title}"
            msg = (
                f'Action item "{task.title}"{meeting_ctx} was due on '
                f"{due_utc.strftime('%Y-%m-%d %H:%M UTC')} and is still {task.status.replace('_', ' ')}."
            )
        elif delta_hours <= 1.0:
            reminder_type = "urgent"
            window_key = f"urgent:{due_utc.strftime('%Y%m%d%H')}"
            severity = "warning"
            mins = max(1, int(round(delta_hours * 60)))
            title = f"Due in ~{mins}m: {task.title}"
            msg = (
                f'Reminder: "{task.title}"{meeting_ctx} is due soon '
                f"({due_utc.strftime('%Y-%m-%d %H:%M UTC')})."
            )
        elif delta_hours <= float(lead_hours):
            reminder_type = "upcoming"
            window_key = f"upcoming:{lead_hours}h:{due_utc.date().isoformat()}"
            severity = "info"
            hrs_rounded = max(1, int(round(delta_hours)))
            title = f"Upcoming Deadline ({hrs_rounded}h): {task.title}"
            msg = (
                f'Reminder: "{task.title}"{meeting_ctx} is due on '
                f"{due_utc.strftime('%Y-%m-%d %H:%M UTC')}."
            )
        else:
            continue

        already_sent = (
            db.query(TaskReminderLog.id)
            .filter(
                TaskReminderLog.action_item_id == task.id,
                TaskReminderLog.user_id == user.id,
                TaskReminderLog.reminder_type == reminder_type,
                TaskReminderLog.window_key == window_key,
            )
            .first()
        )
        if already_sent is not None:
            continue

        channel = "in_app"
        if prefs is None or prefs.email_notifications:
            if email_service.send_email_notification(
                user.email,
                f"[MeetMind AI] {title}",
                f"Hi {user.full_name},\n\n{msg}\n\nManage your tasks in MeetMind AI.",
            ):
                channel = "in_app+email"
                emails_sent += 1

        db.add(
            TaskReminderLog(
                action_item_id=task.id,
                user_id=user.id,
                reminder_type=reminder_type,
                window_key=window_key,
                channel=channel,
            )
        )
        create_in_app_notification(
            db=db,
            user_id=user.id,
            category="overdue" if reminder_type == "overdue" else "reminder",
            severity=severity,
            title=title,
            message=msg,
            link_url="/tasks",
            related_task_id=task.id,
            related_meeting_id=task.meeting_id,
        )
        if reminder_type == "overdue":
            overdue_sent += 1
        else:
            upcoming_sent += 1

    # Also process user-scheduled Reminder rows whose remind_at <= now
    custom_reminders_triggered = 0
    rem_query = (
        db.query(Reminder)
        .options(joinedload(Reminder.user), joinedload(Reminder.meeting), joinedload(Reminder.action_item))
        .filter(Reminder.status == "pending", Reminder.remind_at <= now)
    )
    if target_user_id is not None:
        rem_query = rem_query.filter(Reminder.user_id == target_user_id)

    due_reminders = rem_query.all()
    for rem in due_reminders:
        rem_user = rem.user
        if rem_user is None or not rem_user.is_active:
            continue

        in_app_created = False
        email_delivered = False
        email_error: str | None = None

        if rem.channel in ("in_app", "both"):
            ctx_parts = []
            if rem.meeting:
                ctx_parts.append(f"Meeting: {rem.meeting.title}")
            if rem.action_item:
                ctx_parts.append(f"Task: {rem.action_item.title}")
            ctx_str = f" ({' · '.join(ctx_parts)})" if ctx_parts else ""
            body_text = rem.notes.strip() if rem.notes else f"Scheduled reminder due{ctx_str}."
            create_in_app_notification(
                db=db,
                user_id=rem_user.id,
                category="reminder",
                severity="info",
                title=f"Reminder: {rem.title}",
                message=body_text,
                link_url="/reminders",
                related_task_id=rem.action_item_id,
                related_meeting_id=rem.meeting_id,
            )
            in_app_created = True

        if rem.channel in ("email", "both"):
            if not email_service.is_smtp_configured():
                email_error = "SMTP is not configured on the server; email delivery could not be confirmed."
            else:
                email_body = rem.notes or f"Scheduled reminder: {rem.title}"
                email_delivered = email_service.send_email_notification(
                    rem_user.email,
                    f"[MeetMind AI] Reminder: {rem.title}",
                    f"Hi {rem_user.full_name},\n\n{email_body}\n",
                )
                if email_delivered:
                    emails_sent += 1
                else:
                    email_error = "SMTP rejected or failed to deliver email notification."

        rem.status = "triggered"
        if rem.channel == "in_app":
            rem.delivery_status = "delivered" if in_app_created else "failed"
            rem.delivery_error = None
            rem.delivered_at = now if in_app_created else None
        elif rem.channel == "email":
            rem.delivery_status = "delivered" if email_delivered else "failed"
            rem.delivery_error = email_error
            rem.delivered_at = now if email_delivered else None
        else:  # both
            if in_app_created and email_delivered:
                rem.delivery_status = "delivered"
                rem.delivery_error = None
                rem.delivered_at = now
            elif in_app_created:
                rem.delivery_status = "partial"
                rem.delivery_error = email_error
                rem.delivered_at = now
            else:
                rem.delivery_status = "failed"
                rem.delivery_error = email_error or "Notification delivery failed."
                rem.delivered_at = None

        custom_reminders_triggered += 1

    db.commit()
    return ReminderScanResponse(
        checked_tasks=len(tasks),
        upcoming_sent=upcoming_sent,
        overdue_sent=overdue_sent,
        emails_sent=emails_sent,
        custom_reminders_triggered=custom_reminders_triggered,
    )


def extract_tasks_from_recording_transcript(
    recording_id: int,
    current_user: User,
    db: Session,
    language: str | None = None,
) -> list[ActionItem]:
    """Extract and persist tasks directly from a completed recording transcript."""
    rec = summary_service.get_authorized_recording(recording_id, current_user, db)
    transcript = (
        db.query(Transcript)
        .options(joinedload(Transcript.segments))
        .filter(Transcript.recording_id == rec.id)
        .first()
    )
    if transcript is None or transcript.status != "completed":
        raise HTTPException(
            status_code=400,
            detail="Complete speech-to-text transcription before extracting tasks.",
        )

    segments = sorted(transcript.segments or [], key=lambda s: s.segment_index)
    if not segments:
        raise HTTPException(status_code=400, detail="Transcript has no segments to analyze.")

    chosen_language = (
        language
        or transcript.target_language
        or transcript.detected_language
        or (transcript.source_language if transcript.source_language != "auto" else None)
        or current_user.preferred_language
        or "en"
    )
    use_translated = bool(
        transcript.target_language
        and chosen_language == transcript.target_language
        and any(seg.translated_text for seg in segments)
    )

    lines: list[str] = []
    participants: list[str] = []
    for seg in segments:
        txt = (seg.translated_text if use_translated and seg.translated_text else seg.original_text).strip()
        if not txt:
            continue
        ts = summary_service.format_timestamp_mmss(seg.start_time)
        lines.append(f"[{ts}] {seg.speaker_label}: {txt}")
        if seg.speaker_label and seg.speaker_label not in participants:
            participants.append(seg.speaker_label)

    if rec.meeting_id is not None:
        admitted = (
            db.query(User.full_name)
            .join(MeetingParticipant, MeetingParticipant.user_id == User.id)
            .filter(
                MeetingParticipant.meeting_id == rec.meeting_id,
                MeetingParticipant.status == "admitted",
            )
            .all()
        )
        for (full_name,) in admitted:
            if full_name and full_name not in participants:
                participants.append(full_name)

    meeting_title = rec.meeting.title if rec.meeting else rec.title
    ref_dt = rec.started_at or rec.created_at or datetime.now(timezone.utc)
    reference_date = ensure_utc(ref_dt).date().isoformat()

    try:
        extracted = groq_service.extract_tasks_from_transcript(
            transcript_lines=lines,
            meeting_title=meeting_title,
            participants=participants,
            language=chosen_language,
            reference_date=reference_date,
        )
    except groq_service.GroqConfigError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Task extraction failed: {exc}") from exc

    existing_titles = {
        row[0].strip().lower()
        for row in db.query(ActionItem.title).filter(ActionItem.recording_id == rec.id).all()
    }

    created_items: list[ActionItem] = []
    for raw in extracted.get("action_items") or []:
        if not isinstance(raw, dict):
            continue
        title = str(raw.get("title") or "").strip()
        if len(title) < 2 or title.lower() in existing_titles:
            continue
        existing_titles.add(title.lower())

        assignee_name = str(raw.get("assignee_name") or "").strip() or None
        if assignee_name and assignee_name.lower() in {"null", "none", "unassigned"}:
            assignee_name = None

        priority = str(raw.get("priority") or "medium").strip().lower()
        if priority not in {"low", "medium", "high"}:
            priority = "medium"

        desc = str(raw.get("description") or "").strip() or None
        if desc and desc.lower() == "null":
            desc = None
        quote = str(raw.get("source_quote") or "").strip() or None
        if quote and quote.lower() == "null":
            quote = None
        src_ts = str(raw.get("source_timestamp") or "").strip() or None
        if src_ts and src_ts.lower() in {"null", "none"}:
            src_ts = None

        assignee_user_id = summary_service._resolve_assignee_user_id(
            assignee_name, rec.meeting_id, current_user, db
        )

        item = ActionItem(
            summary_id=None,
            meeting_id=rec.meeting_id,
            recording_id=rec.id,
            owner_user_id=current_user.id,
            assignee_user_id=assignee_user_id,
            assignee_name=assignee_name,
            title=title[:250],
            description=desc[:3000] if desc else None,
            priority=priority,
            status="pending",
            due_date=summary_service._parse_due_date(raw.get("due_date")),
            source_quote=quote[:1000] if quote else None,
            source_timestamp=src_ts[:32] if src_ts else None,
            is_ai_generated=True,
            is_confirmed=False,
        )
        db.add(item)
        db.flush()
        log_task_event(
            db,
            action_item_id=item.id,
            actor_user_id=current_user.id,
            event_type="extracted",
            new_value=item.title,
            note=f"Extracted from transcript of {rec.title}",
        )
        if assignee_user_id and assignee_user_id != current_user.id:
            create_in_app_notification(
                db=db,
                user_id=assignee_user_id,
                category="assignment",
                severity="info",
                title=f"New Task Assigned: {item.title}",
                message=f'{current_user.full_name} extracted and assigned "{item.title}" to you from {meeting_title}.',
                link_url="/tasks",
                related_task_id=item.id,
                related_meeting_id=rec.meeting_id,
            )
        created_items.append(item)

    db.commit()

    from app.services import rag_service

    for item in created_items:
        rag_service.safe_sync_task(item.id, db)

    if not created_items:
        return []
    ids = [it.id for it in created_items]
    return (
        db.query(ActionItem)
        .options(joinedload(ActionItem.meeting), joinedload(ActionItem.recording))
        .filter(ActionItem.id.in_(ids))
        .order_by(ActionItem.id.asc())
        .all()
    )


def compute_task_stats(tasks: list[ActionItem], scope: str = "team") -> TaskStatsResponse:
    """Compute transparent completion statistics and per-assignee breakdown."""
    now = datetime.now(timezone.utc)
    soon_cutoff = now + timedelta(hours=48)
    total = len(tasks)
    pending = 0
    in_progress = 0
    completed = 0
    overdue = 0
    due_soon = 0
    by_priority = {"high": 0, "medium": 0, "low": 0}
    assignee_map: dict[str, dict] = {}

    for t in tasks:
        if t.status == "completed":
            completed += 1
        elif t.status == "in_progress":
            in_progress += 1
        else:
            pending += 1

        if t.priority in by_priority:
            by_priority[t.priority] += 1

        due_utc = ensure_utc(t.due_date) if t.due_date else None
        is_over = bool(due_utc is not None and t.status != "completed" and due_utc < now)
        if is_over:
            overdue += 1
        elif due_utc is not None and t.status != "completed" and now <= due_utc <= soon_cutoff:
            due_soon += 1

        label = t.assignee_name or "Unassigned"
        bucket = assignee_map.setdefault(
            label,
            {"assignee_name": label, "total": 0, "completed": 0, "pending": 0, "overdue": 0},
        )
        bucket["total"] += 1
        if t.status == "completed":
            bucket["completed"] += 1
        else:
            bucket["pending"] += 1
        if is_over:
            bucket["overdue"] += 1

    completion_rate = round((completed / total) * 100.0, 1) if total > 0 else 0.0
    return TaskStatsResponse(
        scope=scope,
        total=total,
        pending=pending,
        in_progress=in_progress,
        completed=completed,
        overdue=overdue,
        due_soon=due_soon,
        completion_rate=completion_rate,
        by_priority=by_priority,
        by_assignee=sorted(assignee_map.values(), key=lambda x: (-x["total"], x["assignee_name"].lower())),
    )
