"""REST endpoints for Phase 7 In-App Notification Center and Smart Reminder Scans."""

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_user
from app.database.connection import get_db
from app.models.notification import InAppNotification
from app.models.user import User
from app.schemas.notification import (
    NotificationListResponse,
    NotificationRead,
    ReminderScanResponse,
)
from app.services import reminder_service

router = APIRouter(prefix="/api/notifications", tags=["Notifications & Reminders"])


@router.get("", response_model=NotificationListResponse)
def list_notifications(
    unread_only: bool = Query(default=False),
    limit: int = Query(default=40, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationListResponse:
    """List persistent in-app notifications for the current user."""
    base_q = db.query(InAppNotification).filter(InAppNotification.user_id == current_user.id)
    unread_count = base_q.filter(InAppNotification.is_read.is_(False)).count()

    q = base_q
    if unread_only:
        q = q.filter(InAppNotification.is_read.is_(False))

    rows = q.order_by(InAppNotification.created_at.desc(), InAppNotification.id.desc()).limit(limit).all()
    return NotificationListResponse(
        unread_count=unread_count,
        notifications=[NotificationRead.model_validate(r) for r in rows],
    )


@router.post("/{notification_id}/read", response_model=NotificationRead)
def mark_notification_read(
    notification_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> NotificationRead:
    """Mark a single notification as read."""
    notif = (
        db.query(InAppNotification)
        .filter(InAppNotification.id == notification_id)
        .first()
    )
    if notif is None:
        raise HTTPException(status_code=404, detail="Notification not found.")
    if notif.user_id != current_user.id:
        raise HTTPException(status_code=403, detail="Not authorized to modify this notification.")

    if not notif.is_read:
        notif.is_read = True
        notif.read_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(notif)
    return NotificationRead.model_validate(notif)


@router.post("/read-all")
def mark_all_notifications_read(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, int]:
    """Mark all unread notifications as read for the current user."""
    now = datetime.now(timezone.utc)
    updated = (
        db.query(InAppNotification)
        .filter(InAppNotification.user_id == current_user.id, InAppNotification.is_read.is_(False))
        .update({"is_read": True, "read_at": now})
    )
    db.commit()
    return {"marked_read": int(updated)}


@router.post("/run-reminder-check", response_model=ReminderScanResponse)
def trigger_user_reminder_check(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReminderScanResponse:
    """Run smart deadline & overdue reminder scan for the current user's tasks."""
    return reminder_service.scan_and_dispatch_reminders(db, target_user_id=current_user.id)
