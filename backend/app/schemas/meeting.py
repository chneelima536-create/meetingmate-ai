"""Pydantic schemas for meetings, participants, invitations, and chat messages."""

import re
from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.languages import SUPPORTED_LANGUAGE_CODES

MEETING_CODE_PATTERN = re.compile(r"^mm-[a-z0-9]{4}-[a-z0-9]{4}$")


def validate_meeting_code_format(value: str) -> str:
    """Validate and normalize a meeting code (e.g. mm-abcd-ef12)."""
    cleaned = value.strip().lower()
    if not MEETING_CODE_PATTERN.match(cleaned):
        raise ValueError("Invalid meeting ID format. Expected format like mm-xxxx-xxxx.")
    return cleaned


class MeetingCreate(BaseModel):
    """Request payload to create or schedule a new meeting."""

    title: str = Field(..., min_length=2, max_length=200)
    description: str | None = Field(default=None, max_length=1000)
    scheduled_at: datetime | None = None
    waiting_room_enabled: bool = True
    start_immediately: bool = False
    language: str = Field(default="en")

    @field_validator("title")
    @classmethod
    def clean_title(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Meeting title must be at least 2 characters.")
        return cleaned

    @field_validator("description")
    @classmethod
    def clean_description(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @field_validator("language")
    @classmethod
    def check_language(cls, value: str) -> str:
        code = value.strip().lower()
        if code not in SUPPORTED_LANGUAGE_CODES:
            raise ValueError(f"Unsupported language code '{value}'.")
        return code


class MeetingJoinRequest(BaseModel):
    """Optional invite token when requesting to join a meeting."""

    invite_token: str | None = Field(default=None, max_length=128)


class MeetingInviteCreate(BaseModel):
    """Create a shareable invitation for a meeting."""

    invitee_email: EmailStr | None = None
    expires_hours: int = Field(default=72, ge=1, le=720)


class HostParticipantAction(BaseModel):
    """Host moderation action targeting a participant."""

    user_id: int
    action: Literal["admit", "reject", "mute", "remove"]


class MeetingLockUpdate(BaseModel):
    """Toggle meeting lock state."""

    is_locked: bool


class WaitingRoomToggleUpdate(BaseModel):
    """Toggle waiting room requirement."""

    waiting_room_enabled: bool


class MeetingLanguageUpdate(BaseModel):
    """Host request to override speech/AI language for a specific meeting."""

    language: str

    @field_validator("language")
    @classmethod
    def check_language(cls, value: str) -> str:
        from app.core.languages import validate_supported_language

        checked = validate_supported_language(value, allow_auto=False)
        if not checked:
            raise ValueError("language is required.")
        return checked


class ParticipantRead(BaseModel):
    """Serialized participant entry."""

    user_id: int
    full_name: str
    email: str | None = None
    avatar_url: str | None = None
    role: str
    status: str
    is_muted_by_host: bool
    joined_at: datetime | None = None


class InvitationRead(BaseModel):
    """Serialized meeting invitation."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    invite_token: str
    invitee_email: str | None = None
    invite_link: str
    is_active: bool
    expires_at: datetime | None = None
    created_at: datetime


class ChatMessageRead(BaseModel):
    """Serialized meeting chat message."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    meeting_id: int
    sender_id: int
    sender_name: str
    content: str
    created_at: datetime


class MeetingRead(BaseModel):
    """Meeting summary and metadata."""

    id: int
    meeting_code: str
    room_uuid: str
    title: str
    description: str | None = None
    host_id: int
    host_name: str
    status: str
    is_locked: bool
    waiting_room_enabled: bool
    language: str
    scheduled_at: datetime | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    created_at: datetime
    participant_count: int = 0
    my_role: str | None = None
    my_status: str | None = None
    invite_link: str | None = None


class MeetingDetailRead(MeetingRead):
    """Detailed meeting info (participants & invitations visible only to authorized members)."""

    participants: list[ParticipantRead] = []
    invitations: list[InvitationRead] = []


class MeetingJoinResponse(BaseModel):
    """Result of requesting to join a meeting."""

    meeting: MeetingRead
    participant_status: str
    participant_role: str
    ice_servers: list[dict] = []
    message: str
