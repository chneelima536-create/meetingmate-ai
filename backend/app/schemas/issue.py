"""Pydantic schemas for Phase 8 intelligent meeting issue and unwanted content detection."""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

ISSUE_CATEGORIES = {
    "off_topic",
    "spam_repetition",
    "inappropriate_language",
    "suspicious_pattern",
    "contradiction",
    "unresolved_question",
    "risk",
    "recording_interruption",
    "transcription_failure",
    "missing_audio",
    "low_audio_quality",
}

ISSUE_SEVERITIES = {"low", "medium", "high", "critical"}
ISSUE_STATUSES = {"open", "dismissed", "resolved"}


class RealtimeIssueCheckRequest(BaseModel):
    """Non-blocking real-time transcript/chat segment check during an active meeting."""

    text: str = Field(..., min_length=1, max_length=4000)
    speaker_label: str | None = Field(default=None, max_length=120)
    timestamp: str | None = Field(default="00:00", max_length=32)
    sensitivity: Literal["low", "medium", "high"] | None = None


class AnalyzeIssuesRequest(BaseModel):
    """Configuration for running meeting issue & quality detection on a recording."""

    sensitivity: Literal["low", "medium", "high"] | None = None
    custom_terms: list[str] | None = None
    preserve_reviewed: bool = True

    @field_validator("custom_terms")
    @classmethod
    def clean_terms(cls, value: list[str] | None) -> list[str] | None:
        if not value:
            return None
        cleaned = [t.strip() for t in value if t and t.strip()]
        return cleaned[:50] or None


class IssueUpdateRequest(BaseModel):
    """Update status (dismiss false positive, resolve, or reopen) and optional note."""

    status: Literal["open", "dismissed", "resolved"]
    resolution_note: str | None = Field(default=None, max_length=1500)

    @field_validator("resolution_note")
    @classmethod
    def clean_note(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None


class MeetingIssueRead(BaseModel):
    """Serialized detected meeting issue with transcript evidence and link metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    meeting_id: int | None = None
    recording_id: int | None = None
    transcript_id: int | None = None
    segment_id: int | None = None
    segment_index: int | None = None
    created_by_id: int
    category: str
    severity: str
    title: str
    explanation: str
    evidence_quote: str | None = None
    speaker_label: str | None = None
    timestamp: str
    sensitivity: str
    detection_source: str
    status: str
    resolution_note: str | None = None
    resolved_by_id: int | None = None
    resolved_by_name: str | None = None
    resolved_at: datetime | None = None
    meeting_title: str | None = None
    meeting_code: str | None = None
    recording_title: str | None = None
    created_at: datetime
    updated_at: datetime


class IssueReportResponse(BaseModel):
    """Complete meeting issue report for a recording."""

    recording_id: int
    meeting_id: int | None = None
    title: str
    sensitivity: str
    ai_analysis_used: bool
    ai_note: str | None = None
    total_issues: int
    open_count: int
    high_severity_count: int
    resolved_count: int
    dismissed_count: int
    counts_by_category: dict[str, int] = {}
    issues: list[MeetingIssueRead] = []


class IssueAlertsSummaryResponse(BaseModel):
    """Dashboard summary of open meeting issues and important alerts."""

    total_open: int
    critical_severity_open: int = 0
    high_severity_open: int
    medium_severity_open: int
    recent_alerts: list[MeetingIssueRead] = []
