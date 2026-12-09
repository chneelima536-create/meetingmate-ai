"""Pydantic schemas for recording consent, uploads, playback, and transcription."""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.languages import validate_supported_language


class RecordingConsentSubmit(BaseModel):
    """Participant consent response or withdrawal."""

    decision: Literal["accept", "decline", "withdraw"]


class RecordingConsentRead(BaseModel):
    """Consent state for a single participant."""

    user_id: int
    full_name: str
    status: str
    responded_at: datetime | None = None


class StartMeetingRecordingRequest(BaseModel):
    """Host request to start recording after consent."""

    media_type: Literal["video", "audio"] = "video"
    title: str | None = Field(default=None, max_length=200)


class RecordingUploadInitRequest(BaseModel):
    """Initialize a chunked upload (from MediaRecorder or file uploader)."""

    title: str = Field(..., min_length=1, max_length=200)
    filename: str = Field(..., min_length=1, max_length=255)
    mime_type: str = Field(default="video/webm", max_length=120)
    media_type: Literal["video", "audio"] = "video"
    source_type: Literal["meeting", "upload", "converter"] = "upload"
    meeting_code: str | None = None
    total_size_bytes: int | None = Field(default=None, ge=0)


class RecordingFinalizeRequest(BaseModel):
    """Finalize a chunked upload or live recording."""

    duration_seconds: float | None = Field(default=None, ge=0)


class RecordingRead(BaseModel):
    """Serialized recording metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    meeting_id: int | None = None
    meeting_code: str | None = None
    user_id: int
    title: str
    source_type: str
    media_type: str
    original_filename: str | None = None
    file_size_bytes: int
    mime_type: str
    duration_seconds: float | None = None
    status: str
    started_at: datetime | None = None
    ended_at: datetime | None = None
    error_message: str | None = None
    transcript_status: str | None = None
    transcript_progress: int | None = None
    created_at: datetime
    updated_at: datetime


class StartTranscriptionRequest(BaseModel):
    """Request to transcribe a recording using configurable Groq STT."""

    language: str = Field(default="auto")
    translate_to: str | None = Field(default=None)

    @field_validator("language")
    @classmethod
    def check_language(cls, value: str) -> str:
        checked = validate_supported_language(value, allow_auto=True)
        if not checked:
            raise ValueError("language is required.")
        return checked

    @field_validator("translate_to")
    @classmethod
    def check_translate_to(cls, value: str | None) -> str | None:
        return validate_supported_language(value, allow_auto=False)


class TranslateTranscriptRequest(BaseModel):
    """Request to translate an existing transcript without overwriting original text."""

    target_language: str
    source_language: str | None = None
    force: bool = False

    @field_validator("target_language")
    @classmethod
    def check_target(cls, value: str) -> str:
        checked = validate_supported_language(value, allow_auto=False)
        if not checked:
            raise ValueError("target_language is required.")
        return checked

    @field_validator("source_language")
    @classmethod
    def check_source(cls, value: str | None) -> str | None:
        return validate_supported_language(value, allow_auto=True)


class TranscriptSegmentRead(BaseModel):
    """Serialized transcript segment."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    transcript_id: int
    recording_id: int
    segment_index: int
    speaker_label: str
    participant_user_id: int | None = None
    start_time: float
    end_time: float
    original_text: str
    translated_text: str | None = None
    detected_language: str | None = None
    confidence: float | None = None
    needs_review: bool
    is_edited: bool


class TranscriptSegmentUpdate(BaseModel):
    """Edit text, speaker label, or review flag on a segment."""

    original_text: str | None = Field(default=None, min_length=1, max_length=5000)
    speaker_label: str | None = Field(default=None, min_length=1, max_length=80)
    needs_review: bool | None = None


class RenameSpeakerRequest(BaseModel):
    """Bulk-rename an auto-assigned speaker label across a transcript."""

    old_label: str = Field(..., min_length=1, max_length=80)
    new_label: str = Field(..., min_length=1, max_length=80)


class TranscriptRead(BaseModel):
    """Full transcript metadata and ordered segments."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    recording_id: int
    meeting_id: int | None = None
    source_language: str
    detected_language: str | None = None
    detected_language_confidence: float | None = None
    language_detection_uncertain: bool = False
    detected_languages: list[str] = []
    target_language: str | None = None
    status: str
    progress_percent: int
    total_chunks: int
    completed_chunks: int
    model_name: str | None = None
    status_message: str | None = None
    error_message: str | None = None
    latest_job_id: int | None = None
    latest_job_uuid: str | None = None
    created_at: datetime
    updated_at: datetime
    segments: list[TranscriptSegmentRead] = []


class ProcessingJobRead(BaseModel):
    """Serialized background job status for long-audio transcription and translation."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    job_uuid: str | None = None
    recording_id: int
    job_type: str
    status: str
    status_message: str | None = None
    progress_percent: int
    attempts: int
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
