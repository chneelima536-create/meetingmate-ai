"""Pydantic schemas for Phase 5 AI meeting summaries, minutes, decisions, and action items."""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.languages import SUPPORTED_LANGUAGE_CODES, validate_supported_language


def _validate_lang(value: str | None) -> str | None:
    return validate_supported_language(value, allow_auto=False)


class DiscussionPointItem(BaseModel):
    """Important topic/discussion point extracted from a meeting transcript."""

    topic: str = Field(..., min_length=1, max_length=250)
    details: str = Field(..., min_length=1, max_length=3000)
    speakers: list[str] = []
    timestamp: str | None = Field(default=None, max_length=32)


class DecisionItem(BaseModel):
    """Explicit decision detected during a meeting."""

    decision: str = Field(..., min_length=1, max_length=1000)
    context: str | None = Field(default=None, max_length=2000)
    owner: str | None = Field(default=None, max_length=120)
    timestamp: str | None = Field(default=None, max_length=32)


class GenerateSummaryRequest(BaseModel):
    """Request to generate or regenerate AI summary, minutes, decisions, and action items."""

    summary_format: Literal["short", "medium", "detailed"] | None = None
    language: str | None = None
    replace_unconfirmed_tasks: bool = True

    @field_validator("language")
    @classmethod
    def check_language(cls, value: str | None) -> str | None:
        return _validate_lang(value)


class TranslateSummaryRequest(BaseModel):
    """Translate an existing summary and minutes into another supported language."""

    target_language: str
    source_language: str | None = None
    force: bool = False

    @field_validator("target_language")
    @classmethod
    def check_target(cls, value: str) -> str:
        checked = _validate_lang(value)
        if not checked:
            raise ValueError("target_language is required.")
        return checked

    @field_validator("source_language")
    @classmethod
    def check_source(cls, value: str | None) -> str | None:
        return validate_supported_language(value, allow_auto=True)


class SummaryUpdateRequest(BaseModel):
    """Edit generated summary, minutes, discussion points, decisions, or follow-up agenda."""

    title: str | None = Field(default=None, min_length=2, max_length=250)
    short_summary: str | None = Field(default=None, min_length=1, max_length=5000)
    detailed_summary: str | None = Field(default=None, min_length=1, max_length=30000)
    executive_summary: str | None = Field(default=None, min_length=1, max_length=20000)
    meeting_minutes: str | None = Field(default=None, min_length=1, max_length=50000)
    discussion_points: list[DiscussionPointItem] | None = None
    decisions: list[DecisionItem] | None = None
    unresolved_questions: list[str] | None = None
    follow_up_agenda: list[str] | None = None


class ActionItemCreate(BaseModel):
    """Create a manual action item or attach a task to a meeting/summary."""

    title: str = Field(..., min_length=2, max_length=250)
    description: str | None = Field(default=None, max_length=3000)
    summary_id: int | None = None
    meeting_id: int | None = None
    recording_id: int | None = None
    assignee_user_id: int | None = None
    assignee_name: str | None = Field(default=None, max_length=120)
    priority: Literal["low", "medium", "high"] = "medium"
    status: Literal["pending", "in_progress", "completed"] = "pending"
    due_date: datetime | None = None

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Task title must be at least 2 characters.")
        return cleaned

    @field_validator("description", "assignee_name")
    @classmethod
    def clean_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None


class ActionItemUpdate(BaseModel):
    """Update task title, assignee, deadline, priority, confirmation, or status."""

    title: str | None = Field(default=None, min_length=2, max_length=250)
    description: str | None = Field(default=None, max_length=3000)
    assignee_user_id: int | None = None
    assignee_name: str | None = Field(default=None, max_length=120)
    priority: Literal["low", "medium", "high"] | None = None
    status: Literal["pending", "in_progress", "completed"] | None = None
    due_date: datetime | None = None
    is_confirmed: bool | None = None
    note: str | None = Field(default=None, max_length=1000)

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Task title must be at least 2 characters.")
        return cleaned


class ActionItemRead(BaseModel):
    """Serialized action item with context and overdue status."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    summary_id: int | None = None
    meeting_id: int | None = None
    recording_id: int | None = None
    owner_user_id: int
    assignee_user_id: int | None = None
    assignee_name: str | None = None
    title: str
    description: str | None = None
    priority: str
    status: str
    due_date: datetime | None = None
    source_quote: str | None = None
    source_timestamp: str | None = None
    is_ai_generated: bool
    is_confirmed: bool
    is_overdue: bool = False
    meeting_title: str | None = None
    meeting_code: str | None = None
    recording_title: str | None = None
    completed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class MeetingSummaryRead(BaseModel):
    """Serialized AI meeting summary with minutes, discussion points, decisions, and tasks."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    recording_id: int
    transcript_id: int
    meeting_id: int | None = None
    created_by_id: int
    title: str
    summary_format: str
    language: str
    short_summary: str | None = None
    detailed_summary: str | None = None
    executive_summary: str
    meeting_minutes: str
    discussion_points: list[DiscussionPointItem] = []
    decisions: list[DecisionItem] = []
    unresolved_questions: list[str] = []
    follow_up_agenda: list[str] = []
    participants: list[str] = []
    model_name: str | None = None
    status: str
    error_message: str | None = None
    recording_title: str | None = None
    meeting_code: str | None = None
    meeting_title: str | None = None
    action_items: list[ActionItemRead] = []
    available_translations: list[str] = []
    generated_at: datetime
    created_at: datetime
    updated_at: datetime
