"""REST endpoints for user-scheduled Reminders with confirmed delivery status."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session, joinedload

from app.core.dependencies import ensure_utc, get_current_user
from app.database.connection import get_db
from app.models.notification import Reminder
from app.models.user import User
from app.schemas.notification import (
    ReminderCreate,
    ReminderRead,
    ReminderScanResponse,
    ReminderUpdate,
)
from app.services import audit_service, reminder_service, summary_service

router = APIRouter(prefix="/api/reminders", tags=["Reminders"])


def _serialize_reminder(rem: Reminder) -> ReminderRead:
    return ReminderRead(
        id=rem.id,
        user_id=rem.user_id,
        meeting_id=rem.meeting_id,
        action_item_id=rem.action_item_id,
        title=rem.title,
        notes=rem.notes,
        remind_at=ensure_utc(rem.remind_at),
        channel=rem.channel,
        status=rem.status,
        delivery_status=rem.delivery_status,
        delivery_error=rem.delivery_error,
        delivered_at=ensure_utc(rem.delivered_at) if rem.delivered_at else None,
        meeting_title=rem.meeting.title if rem.meeting else None,
        task_title=rem.action_item.title if rem.action_item else None,
        created_at=ensure_utc(rem.created_at),
        updated_at=ensure_utc(rem.updated_at),
    )


def _get_authorized_reminder(reminder_id: int, user: User, db: Session) -> Reminder:
    rem = (
        db.query(Reminder)
        .options(joinedload(Reminder.meeting), joinedload(Reminder.action_item))
        .filter(Reminder.id == reminder_id)
        .first()
    )
    if rem is None:
        raise HTTPException(status_code=404, detail="Reminder not found.")
    if rem.user_id != user.id:
        raise HTTPException(status_code=403, detail="Not authorized to access this reminder.")
    return rem


@router.get("", response_model=list[ReminderRead])
def list_reminders(
    status_filter: str | None = Query(
        default=None, alias="status", pattern="^(pending|triggered|completed|cancelled)$"
    ),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ReminderRead]:
    """List reminders belonging to the authenticated user."""
    query = (
        db.query(Reminder)
        .options(joinedload(Reminder.meeting), joinedload(Reminder.action_item))
        .filter(Reminder.user_id == current_user.id)
    )
    if status_filter:
        query = query.filter(Reminder.status == status_filter)
    rows = query.order_by(Reminder.remind_at.asc(), Reminder.id.desc()).all()
    return [_serialize_reminder(r) for r in rows]


@router.post("", response_model=ReminderRead, status_code=status.HTTP_201_CREATED)
def create_reminder(
    payload: ReminderCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReminderRead:
    """Create a scheduled reminder optionally linked to a meeting or action item."""
    if payload.meeting_id is not None and not summary_service.is_user_authorized_for_meeting(
        payload.meeting_id, current_user, db
    ):
        raise HTTPException(status_code=403, detail="Not authorized to link this meeting.")

    if payload.action_item_id is not None:
        summary_service.get_authorized_task(payload.action_item_id, current_user, db)

    rem = Reminder(
        user_id=current_user.id,
        meeting_id=payload.meeting_id,
        action_item_id=payload.action_item_id,
        title=payload.title,
        notes=payload.notes.strip() if payload.notes else None,
        remind_at=ensure_utc(payload.remind_at),
        channel=payload.channel,
        status="pending",
        delivery_status="pending",
    )
    db.add(rem)
    db.flush()
    audit_service.record_audit(
        db,
        action="reminder.create",
        resource_type="reminder",
        resource_id=rem.id,
        user_id=current_user.id,
        details={"title": rem.title, "channel": rem.channel},
    )
    db.commit()

    loaded = _get_authorized_reminder(rem.id, current_user, db)
    return _serialize_reminder(loaded)


@router.patch("/{reminder_id}", response_model=ReminderRead)
def update_reminder(
    reminder_id: int,
    payload: ReminderUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReminderRead:
    """Update reminder schedule, notes, channel, or status."""
    rem = _get_authorized_reminder(reminder_id, current_user, db)
    if payload.title is not None:
        rem.title = payload.title.strip()
    if payload.notes is not None:
        rem.notes = payload.notes.strip() or None
    if payload.remind_at is not None:
        rem.remind_at = ensure_utc(payload.remind_at)
        if rem.status == "triggered" and rem.remind_at > datetime.now(timezone.utc):
            rem.status = "pending"
            rem.delivery_status = "pending"
            rem.delivery_error = None
    if payload.channel is not None:
        rem.channel = payload.channel
    if payload.status is not None:
        rem.status = payload.status

    db.commit()
    loaded = _get_authorized_reminder(rem.id, current_user, db)
    return _serialize_reminder(loaded)


@router.delete("/{reminder_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_reminder(
    reminder_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete a user's reminder."""
    rem = _get_authorized_reminder(reminder_id, current_user, db)
    db.delete(rem)
    audit_service.record_audit(
        db,
        action="reminder.delete",
        resource_type="reminder",
        resource_id=reminder_id,
        user_id=current_user.id,
    )
    db.commit()


@router.post("/scan", response_model=ReminderScanResponse)
def run_reminder_scan(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReminderScanResponse:
    """Trigger immediate evaluation of due reminders and task deadlines for the user."""
    return reminder_service.scan_and_dispatch_reminders(db, target_user_id=current_user.id)
