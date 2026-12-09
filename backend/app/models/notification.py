"""ORM models for Phase 7 smart task reminders, task history, and in-app notifications."""

from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class TaskReminderLog(Base):
    """Deduplication log ensuring each task reminder window is dispatched only once."""

    __tablename__ = "task_reminder_logs"
    __table_args__ = (
        UniqueConstraint(
            "action_item_id",
            "user_id",
            "reminder_type",
            "window_key",
            name="uq_task_reminder_dedup",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    action_item_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("action_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    reminder_type: Mapped[str] = mapped_column(String(32), nullable=False)  # upcoming | urgent | overdue
    window_key: Mapped[str] = mapped_column(String(48), nullable=False)
    channel: Mapped[str] = mapped_column(String(32), default="in_app", nullable=False)
    sent_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)


class TaskActivityLog(Base):
    """Audit trail for task creation, status changes, reassignments, and completions."""

    __tablename__ = "task_activity_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    action_item_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("action_items.id", ondelete="CASCADE"), index=True, nullable=False
    )
    actor_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    old_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    new_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    actor = relationship("User")


class InAppNotification(Base):
    """Persistent user-scoped notifications for reminders, overdue alerts, and meeting issues."""

    __tablename__ = "in_app_notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    category: Mapped[str] = mapped_column(String(40), default="reminder", index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(20), default="info", nullable=False)  # info | warning | critical
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)
    link_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    related_task_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("action_items.id", ondelete="SET NULL"), index=True, nullable=True
    )
    related_meeting_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("meetings.id", ondelete="SET NULL"), index=True, nullable=True
    )
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True, nullable=False)
    read_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, index=True, nullable=False)


class Reminder(Base):
    """User-scheduled or meeting-linked reminder with confirmed delivery tracking."""

    __tablename__ = "reminders"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    meeting_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("meetings.id", ondelete="SET NULL"), index=True, nullable=True
    )
    action_item_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("action_items.id", ondelete="SET NULL"), index=True, nullable=True
    )
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    remind_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True, nullable=False)
    channel: Mapped[str] = mapped_column(String(24), default="in_app", nullable=False)  # in_app | email | both
    status: Mapped[str] = mapped_column(
        String(24), default="pending", index=True, nullable=False
    )  # pending | triggered | completed | cancelled
    delivery_status: Mapped[str] = mapped_column(
        String(24), default="pending", nullable=False
    )  # pending | delivered | partial | failed
    delivery_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    delivered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    user = relationship("User")
    meeting = relationship("Meeting")
    action_item = relationship("ActionItem")
