"""REST endpoints for Phase 5 action items, task assignment, and deadlines."""

from datetime import datetime, timezone
import json

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import ensure_utc, get_current_user
from app.core.languages import validate_supported_language
from app.database.connection import get_db
from app.models.meeting import Meeting, MeetingParticipant
from app.models.recording import Recording
from app.models.summary import ActionItem, MeetingSummary
from app.models.user import User
from app.schemas.notification import TaskActivityRead, TaskStatsResponse
from app.schemas.summary import ActionItemCreate, ActionItemRead, ActionItemUpdate
from app.services import export_service, reminder_service, summary_service, translation_service

router = APIRouter(prefix="/api/tasks", tags=["Action Items & Tasks"])


def _task_query(db: Session):
    return db.query(ActionItem).options(
        joinedload(ActionItem.meeting),
        joinedload(ActionItem.recording),
    )


@router.get("", response_model=list[ActionItemRead])
def list_tasks(
    status_filter: str | None = Query(default=None, alias="status", pattern="^(pending|in_progress|completed)$"),
    priority: str | None = Query(default=None, pattern="^(low|medium|high)$"),
    overdue_only: bool = Query(default=False),
    assigned_to_me: bool = Query(default=False),
    scope: str = Query(default="team", pattern="^(team|mine)$"),
    assignee_user_id: int | None = Query(default=None),
    meeting_id: int | None = Query(default=None),
    summary_id: int | None = Query(default=None),
    due_from: datetime | None = Query(default=None),
    due_to: datetime | None = Query(default=None),
    search: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ActionItemRead]:
    """List authorized action items with filtering by scope, status, priority, overdue, assignee, deadline, or meeting."""
    meeting_ids = summary_service.authorized_meeting_ids_for_user(current_user, db)
    query = (
        _task_query(db)
        .outerjoin(Recording, ActionItem.recording_id == Recording.id)
        .filter(
            or_(
                ActionItem.owner_user_id == current_user.id,
                ActionItem.assignee_user_id == current_user.id,
                Recording.user_id == current_user.id,
                ActionItem.meeting_id.in_(meeting_ids) if meeting_ids else False,
            )
        )
    )

    if status_filter:
        query = query.filter(ActionItem.status == status_filter)
    if priority:
        query = query.filter(ActionItem.priority == priority)
    if assigned_to_me or scope == "mine":
        query = query.filter(
            or_(
                ActionItem.assignee_user_id == current_user.id,
                (ActionItem.assignee_user_id.is_(None) & (ActionItem.owner_user_id == current_user.id)),
            )
            if scope == "mine" and not assigned_to_me
            else (ActionItem.assignee_user_id == current_user.id)
        )
    if assignee_user_id is not None:
        query = query.filter(ActionItem.assignee_user_id == assignee_user_id)
    if meeting_id is not None:
        query = query.filter(ActionItem.meeting_id == meeting_id)
    if summary_id is not None:
        query = query.filter(ActionItem.summary_id == summary_id)
    if due_from is not None:
        query = query.filter(ActionItem.due_date >= ensure_utc(due_from))
    if due_to is not None:
        query = query.filter(ActionItem.due_date <= ensure_utc(due_to))
    if search and search.strip():
        needle = f"%{search.strip()}%"
        query = query.filter(
            or_(
                ActionItem.title.ilike(needle),
                ActionItem.description.ilike(needle),
                ActionItem.assignee_name.ilike(needle),
            )
        )

    rows = query.order_by(
        ActionItem.status == "completed",
        ActionItem.due_date.is_(None),
        ActionItem.due_date.asc(),
        ActionItem.created_at.desc(),
    ).all()

    serialized = [summary_service.serialize_action_item(item) for item in rows]
    if overdue_only:
        serialized = [item for item in serialized if item.is_overdue]
    return serialized


@router.get("/stats", response_model=TaskStatsResponse)
def get_task_statistics(
    scope: str = Query(default="team", pattern="^(team|mine)$"),
    meeting_id: int | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> TaskStatsResponse:
    """Return individual or team task completion statistics and per-assignee breakdown."""
    meeting_ids = summary_service.authorized_meeting_ids_for_user(current_user, db)
    query = (
        db.query(ActionItem)
        .outerjoin(Recording, ActionItem.recording_id == Recording.id)
        .filter(
            or_(
                ActionItem.owner_user_id == current_user.id,
                ActionItem.assignee_user_id == current_user.id,
                Recording.user_id == current_user.id,
                ActionItem.meeting_id.in_(meeting_ids) if meeting_ids else False,
            )
        )
    )
    if scope == "mine":
        query = query.filter(
            or_(
                ActionItem.assignee_user_id == current_user.id,
                (ActionItem.assignee_user_id.is_(None) & (ActionItem.owner_user_id == current_user.id)),
            )
        )
    if meeting_id is not None:
        query = query.filter(ActionItem.meeting_id == meeting_id)

    rows = query.distinct().all()
    return reminder_service.compute_task_stats(rows, scope=scope)


@router.get("/assignees")
def list_assignable_users(
    meeting_id: int | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """Return user options available for task assignment."""
    users_by_id: dict[int, User] = {current_user.id: current_user}

    if meeting_id is not None:
        if not summary_service.is_user_authorized_for_meeting(meeting_id, current_user, db):
            raise HTTPException(status_code=403, detail="Not authorized to access this meeting.")
        meeting_ids = [meeting_id]
    else:
        meeting_ids = summary_service.authorized_meeting_ids_for_user(current_user, db)

    if meeting_ids:
        part_users = (
            db.query(User)
            .join(MeetingParticipant, MeetingParticipant.user_id == User.id)
            .filter(
                MeetingParticipant.meeting_id.in_(meeting_ids),
                MeetingParticipant.status == "admitted",
            )
            .all()
        )
        for u in part_users:
            users_by_id[u.id] = u

    return [
        {
            "id": u.id,
            "full_name": u.full_name,
            "email": u.email,
        }
        for u in sorted(users_by_id.values(), key=lambda x: x.full_name.lower())
    ]


@router.get("/export")
def export_tasks(
    fmt: str = Query(default="csv", pattern="^(csv|pdf|json)$"),
    scope: str = Query(default="team", pattern="^(team|mine)$"),
    status_filter: str | None = Query(default=None, alias="status", pattern="^(pending|in_progress|completed)$"),
    priority: str | None = Query(default=None, pattern="^(low|medium|high)$"),
    meeting_id: int | None = Query(default=None),
    lang: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Response:
    """Export authorized action items as UTF-8 CSV, Unicode PDF, or JSON."""
    target_lang = None
    if lang:
        try:
            target_lang = validate_supported_language(lang, allow_auto=False)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    tasks = list_tasks(
        status_filter=status_filter,
        priority=priority,
        overdue_only=False,
        assigned_to_me=False,
        scope=scope,
        assignee_user_id=None,
        meeting_id=meeting_id,
        summary_id=None,
        due_from=None,
        due_to=None,
        search=None,
        current_user=current_user,
        db=db,
    )

    translated_map: dict[int, dict] = {}
    if target_lang and tasks:
        for t in tasks:
            try:
                tr = translation_service.translate_action_item(
                    task_id=t.id,
                    target_language=target_lang,
                    current_user=current_user,
                    db=db,
                )
                translated_map[t.id] = tr.payload
            except HTTPException:
                break

    if fmt == "json":
        rows = [
            {
                **t.model_dump(mode="json"),
                "title": translated_map.get(t.id, {}).get("title") or t.title,
                "description": (
                    translated_map[t.id].get("description")
                    if t.id in translated_map
                    else t.description
                ),
            }
            for t in tasks
        ]
        return Response(
            content=json.dumps(rows, ensure_ascii=False, indent=2),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="action_items.json"'},
        )

    if fmt == "pdf":
        pdf_bytes = export_service.export_tasks_pdf(
            tasks,
            language=target_lang or current_user.preferred_language or "en",
            translated_map=translated_map,
        )
        return Response(
            content=pdf_bytes,
            media_type="application/pdf",
            headers={"Content-Disposition": 'attachment; filename="action_items.pdf"'},
        )

    csv_bytes = export_service.export_tasks_csv(tasks, translated_map=translated_map)
    return Response(
        content=csv_bytes,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="action_items.csv"'},
    )


@router.post("", response_model=ActionItemRead, status_code=status.HTTP_201_CREATED)
def create_task(
    payload: ActionItemCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ActionItemRead:
    """Create a new manual action item, optionally linked to a summary, meeting, or recording."""
    summary_id = payload.summary_id
    meeting_id = payload.meeting_id
    recording_id = payload.recording_id

    if summary_id is not None:
        summary = summary_service.get_authorized_summary(summary_id, current_user, db)
        meeting_id = meeting_id or summary.meeting_id
        recording_id = recording_id or summary.recording_id

    if recording_id is not None:
        rec = summary_service.get_authorized_recording(recording_id, current_user, db)
        meeting_id = meeting_id or rec.meeting_id

    if meeting_id is not None:
        if not summary_service.is_user_authorized_for_meeting(meeting_id, current_user, db):
            raise HTTPException(status_code=403, detail="Not authorized to add tasks to this meeting.")

    assignee_user_id = payload.assignee_user_id
    assignee_name = payload.assignee_name
    if assignee_user_id is not None:
        assignee_user = db.query(User).filter(User.id == assignee_user_id, User.is_active.is_(True)).first()
        if assignee_user is None:
            raise HTTPException(status_code=404, detail="Assigned user not found.")
        if not assignee_name:
            assignee_name = assignee_user.full_name
    elif assignee_name:
        assignee_user_id = summary_service._resolve_assignee_user_id(
            assignee_name, meeting_id, current_user, db
        )

    now = datetime.now(timezone.utc)
    due_dt = ensure_utc(payload.due_date) if payload.due_date else None
    task = ActionItem(
        summary_id=summary_id,
        meeting_id=meeting_id,
        recording_id=recording_id,
        owner_user_id=current_user.id,
        assignee_user_id=assignee_user_id,
        assignee_name=assignee_name,
        title=payload.title,
        description=payload.description,
        priority=payload.priority,
        status=payload.status,
        due_date=due_dt,
        is_ai_generated=False,
        is_confirmed=True,
        completed_at=now if payload.status == "completed" else None,
    )
    db.add(task)
    db.flush()
    reminder_service.log_task_event(
        db,
        action_item_id=task.id,
        actor_user_id=current_user.id,
        event_type="created",
        new_value=task.title,
    )
    if assignee_user_id and assignee_user_id != current_user.id:
        reminder_service.create_in_app_notification(
            db=db,
            user_id=assignee_user_id,
            category="assignment",
            severity="info",
            title=f"Task Assigned: {task.title}",
            message=f'{current_user.full_name} assigned "{task.title}" to you.',
            link_url="/tasks",
            related_task_id=task.id,
            related_meeting_id=meeting_id,
        )
    db.commit()
    from app.services import rag_service

    rag_service.safe_sync_task(task.id, db)
    loaded = _task_query(db).filter(ActionItem.id == task.id).first()
    return summary_service.serialize_action_item(loaded)


@router.patch("/{task_id}", response_model=ActionItemRead)
def update_task(
    task_id: int,
    payload: ActionItemUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ActionItemRead:
    """Update task details, assignee, deadline, priority, confirmation, or completion status."""
    task = summary_service.get_authorized_task(task_id, current_user, db)
    fields = payload.model_fields_set
    old_status = task.status
    old_assignee = task.assignee_name
    old_assignee_id = task.assignee_user_id
    old_due = task.due_date

    if "title" in fields and payload.title is not None:
        task.title = payload.title
    if "description" in fields:
        task.description = payload.description.strip() if payload.description else None
    if "priority" in fields and payload.priority is not None:
        if payload.priority != task.priority:
            reminder_service.log_task_event(
                db, task.id, current_user.id, "priority_changed", task.priority, payload.priority
            )
        task.priority = payload.priority
    if "due_date" in fields:
        new_due = ensure_utc(payload.due_date) if payload.due_date else None
        if new_due != old_due:
            reminder_service.log_task_event(
                db,
                task.id,
                current_user.id,
                "deadline_updated",
                old_due.isoformat() if old_due else None,
                new_due.isoformat() if new_due else None,
            )
        task.due_date = new_due
    if "is_confirmed" in fields and payload.is_confirmed is not None:
        task.is_confirmed = payload.is_confirmed

    if "assignee_user_id" in fields:
        if payload.assignee_user_id is None:
            task.assignee_user_id = None
        else:
            assignee_user = (
                db.query(User)
                .filter(User.id == payload.assignee_user_id, User.is_active.is_(True))
                .first()
            )
            if assignee_user is None:
                raise HTTPException(status_code=404, detail="Assigned user not found.")
            task.assignee_user_id = assignee_user.id
            if "assignee_name" not in fields or not payload.assignee_name:
                task.assignee_name = assignee_user.full_name

    if "assignee_name" in fields:
        cleaned_name = payload.assignee_name.strip() if payload.assignee_name else None
        task.assignee_name = cleaned_name
        if "assignee_user_id" not in fields:
            task.assignee_user_id = summary_service._resolve_assignee_user_id(
                cleaned_name, task.meeting_id, current_user, db
            )

    if task.assignee_user_id != old_assignee_id or task.assignee_name != old_assignee:
        reminder_service.log_task_event(
            db, task.id, current_user.id, "reassigned", old_assignee, task.assignee_name
        )
        if task.assignee_user_id and task.assignee_user_id != current_user.id and task.assignee_user_id != old_assignee_id:
            reminder_service.create_in_app_notification(
                db=db,
                user_id=task.assignee_user_id,
                category="assignment",
                severity="info",
                title=f"Task Assigned: {task.title}",
                message=f'{current_user.full_name} assigned "{task.title}" to you.',
                link_url="/tasks",
                related_task_id=task.id,
                related_meeting_id=task.meeting_id,
            )

    if "status" in fields and payload.status is not None:
        task.status = payload.status
        if payload.status == "completed":
            if task.completed_at is None:
                task.completed_at = datetime.now(timezone.utc)
        else:
            task.completed_at = None
        if payload.status != old_status:
            reminder_service.log_task_event(
                db, task.id, current_user.id, "status_changed", old_status, payload.status
            )
            if payload.status == "completed" and task.owner_user_id != current_user.id:
                reminder_service.create_in_app_notification(
                    db=db,
                    user_id=task.owner_user_id,
                    category="task_completed",
                    severity="info",
                    title=f"Task Completed: {task.title}",
                    message=f'{current_user.full_name} marked "{task.title}" as completed.',
                    link_url="/tasks",
                    related_task_id=task.id,
                    related_meeting_id=task.meeting_id,
                )

    if "note" in fields and payload.note and payload.note.strip():
        reminder_service.log_task_event(
            db,
            task.id,
            current_user.id,
            "note_added",
            note=payload.note.strip(),
        )

    db.commit()
    from app.services import rag_service

    rag_service.safe_sync_task(task.id, db)
    loaded = _task_query(db).filter(ActionItem.id == task.id).first()
    return summary_service.serialize_action_item(loaded)


@router.post("/{task_id}/confirm", response_model=ActionItemRead)
def confirm_task(
    task_id: int,
    payload: ActionItemUpdate | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ActionItemRead:
    """Confirm an AI-suggested action item and optionally refine assignee/deadline."""
    if payload is not None:
        merged = payload.model_copy(update={"is_confirmed": True})
        return update_task(task_id, merged, current_user, db)

    task = summary_service.get_authorized_task(task_id, current_user, db)
    task.is_confirmed = True
    reminder_service.log_task_event(db, task.id, current_user.id, "confirmed", "false", "true")
    db.commit()
    from app.services import rag_service

    rag_service.safe_sync_task(task.id, db)
    loaded = _task_query(db).filter(ActionItem.id == task.id).first()
    return summary_service.serialize_action_item(loaded)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_task(
    task_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete an action item."""
    task = summary_service.get_authorized_task(task_id, current_user, db)
    deleted_task_id = task.id
    db.delete(task)
    db.commit()
    from app.services import rag_service

    rag_service.safe_delete_task_vectors(deleted_task_id)


@router.get("/{task_id}/history", response_model=list[TaskActivityRead])
def get_task_activity_history(
    task_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[TaskActivityRead]:
    """Return completion, reassignment, and deadline change history for a task."""
    summary_service.get_authorized_task(task_id, current_user, db)
    return reminder_service.get_task_history(task_id, db)


@router.post("/extract/recordings/{recording_id}", response_model=list[ActionItemRead])
def extract_tasks_from_recording(
    recording_id: int,
    language: str | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ActionItemRead]:
    """Automatically extract tasks, assignees, deadlines, and priorities from a completed transcript."""
    items = reminder_service.extract_tasks_from_recording_transcript(
        recording_id=recording_id,
        current_user=current_user,
        db=db,
        language=language,
    )
    return [summary_service.serialize_action_item(item) for item in items]
