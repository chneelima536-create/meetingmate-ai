"""Pydantic schemas for Phase 7 smart reminders, task history, and in-app notifications."""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator


class NotificationRead(BaseModel):
    """Serialized in-app notification record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    category: str
    severity: str
    title: str
    message: str
    link_url: str | None = None
    related_task_id: int | None = None
    related_meeting_id: int | None = None
    is_read: bool
    read_at: datetime | None = None
    created_at: datetime


class NotificationListResponse(BaseModel):
    """Paginated notification list with unread count."""

    unread_count: int
    notifications: list[NotificationRead]


class ReminderScanResponse(BaseModel):
    """Summary of a reminder scan execution."""

    checked_tasks: int
    upcoming_sent: int
    overdue_sent: int
    emails_sent: int
    custom_reminders_triggered: int = 0


class ReminderCreate(BaseModel):
    """Create a custom, meeting-linked, or task-linked reminder."""

    title: str = Field(..., min_length=2, max_length=250)
    notes: str | None = Field(default=None, max_length=2000)
    remind_at: datetime
    meeting_id: int | None = None
    action_item_id: int | None = None
    channel: Literal["in_app", "email", "both"] = "in_app"

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Reminder title must be at least 2 characters.")
        return cleaned


class ReminderUpdate(BaseModel):
    """Update a scheduled reminder."""

    title: str | None = Field(default=None, min_length=2, max_length=250)
    notes: str | None = Field(default=None, max_length=2000)
    remind_at: datetime | None = None
    channel: Literal["in_app", "email", "both"] | None = None
    status: Literal["pending", "triggered", "completed", "cancelled"] | None = None


class ReminderRead(BaseModel):
    """Serialized reminder with explicit delivery confirmation fields."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    meeting_id: int | None = None
    action_item_id: int | None = None
    title: str
    notes: str | None = None
    remind_at: datetime
    channel: str
    status: str
    delivery_status: str
    delivery_error: str | None = None
    delivered_at: datetime | None = None
    meeting_title: str | None = None
    task_title: str | None = None
    created_at: datetime
    updated_at: datetime


class TaskActivityRead(BaseModel):
    """Serialized task activity / completion history entry."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    action_item_id: int
    actor_user_id: int | None = None
    actor_name: str | None = None
    event_type: str
    old_value: str | None = None
    new_value: str | None = None
    note: str | None = None
    created_at: datetime


class TaskStatsResponse(BaseModel):
    """Individual or team task completion statistics."""

    scope: str
    total: int
    pending: int
    in_progress: int
    completed: int
    overdue: int
    due_soon: int
    completion_rate: float
    by_priority: dict[str, int]
    by_assignee: list[dict]
