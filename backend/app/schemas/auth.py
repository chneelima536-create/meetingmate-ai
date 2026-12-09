"""Pydantic schemas for authentication, user profile, preferences, and sessions."""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.core.languages import SUPPORTED_LANGUAGE_CODES, validate_supported_language


def _validate_password_strength(value: str) -> str:
    """Ensure password meets length and complexity rules."""
    if len(value) < 8:
        raise ValueError("Password must be at least 8 characters long.")
    if len(value.encode("utf-8")) > 72:
        raise ValueError("Password must not exceed 72 bytes.")
    has_letter = any(ch.isalpha() for ch in value)
    has_digit = any(ch.isdigit() for ch in value)
    if not (has_letter and has_digit):
        raise ValueError("Password must contain at least one letter and one number.")
    return value


def _validate_language_code(value: str, allow_auto: bool = False) -> str:
    """Validate language code against supported languages."""
    checked = validate_supported_language(value, allow_auto=allow_auto)
    if not checked:
        raise ValueError("Language code cannot be empty.")
    return checked


class UserPreferenceRead(BaseModel):
    """Serialized user preference settings."""

    model_config = ConfigDict(from_attributes=True)

    interface_language: str
    meeting_speech_language: str
    summary_output_language: str = "auto"
    translation_source_language: str = "auto"
    translation_target_language: str = "en"
    auto_detect_language: bool = True
    summary_format: str
    email_notifications: bool
    reminder_notifications: bool
    reminder_lead_hours: int = 24
    issue_sensitivity: str = "medium"
    custom_flagged_terms: str | None = None
    timezone: str
    updated_at: datetime


class UserPreferenceUpdate(BaseModel):
    """Update payload for user preferences."""

    interface_language: str | None = None
    meeting_speech_language: str | None = None
    summary_output_language: str | None = None
    translation_source_language: str | None = None
    translation_target_language: str | None = None
    auto_detect_language: bool | None = None
    summary_format: Literal["short", "medium", "detailed"] | None = None
    email_notifications: bool | None = None
    reminder_notifications: bool | None = None
    reminder_lead_hours: int | None = Field(default=None, ge=1, le=168)
    issue_sensitivity: Literal["low", "medium", "high"] | None = None
    custom_flagged_terms: str | None = Field(default=None, max_length=2000)
    timezone: str | None = Field(default=None, min_length=1, max_length=64)

    @field_validator("interface_language", "translation_target_language")
    @classmethod
    def check_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_language_code(value, allow_auto=False)

    @field_validator("meeting_speech_language", "summary_output_language", "translation_source_language")
    @classmethod
    def check_language_or_auto(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_language_code(value, allow_auto=True)


class UserRead(BaseModel):
    """Public user profile returned by API endpoints."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    full_name: str
    email: EmailStr
    avatar_url: str | None = None
    job_title: str | None = None
    bio: str | None = None
    role: str
    preferred_language: str
    is_active: bool
    created_at: datetime
    updated_at: datetime
    preferences: UserPreferenceRead | None = None


class UserUpdate(BaseModel):
    """Payload for updating authenticated user profile fields."""

    full_name: str | None = Field(default=None, min_length=2, max_length=120)
    email: EmailStr | None = None
    job_title: str | None = Field(default=None, max_length=120)
    bio: str | None = Field(default=None, max_length=500)
    preferred_language: str | None = None

    @field_validator("full_name", "job_title", "bio")
    @classmethod
    def strip_text(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned if cleaned else None

    @field_validator("full_name")
    @classmethod
    def check_full_name_non_empty(cls, value: str | None) -> str | None:
        if value is not None and len(value) < 2:
            raise ValueError("Full name must be at least 2 characters.")
        return value

    @field_validator("preferred_language")
    @classmethod
    def check_language(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_language_code(value)


class RegisterRequest(BaseModel):
    """User registration request payload."""

    full_name: str = Field(..., min_length=2, max_length=120)
    email: EmailStr
    password: str = Field(..., min_length=8, max_length=72)
    preferred_language: str = Field(default="en")

    @field_validator("full_name")
    @classmethod
    def clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 2:
            raise ValueError("Full name must be at least 2 characters long.")
        return cleaned

    @field_validator("password")
    @classmethod
    def check_password(cls, value: str) -> str:
        return _validate_password_strength(value)

    @field_validator("preferred_language")
    @classmethod
    def check_language(cls, value: str) -> str:
        return _validate_language_code(value)


class LoginRequest(BaseModel):
    """User login request payload."""

    email: EmailStr
    password: str = Field(..., min_length=1, max_length=72)


class AuthResponse(BaseModel):
    """JWT authentication response with user details."""

    access_token: str
    token_type: str = "bearer"
    expires_at: datetime
    user: UserRead


class ForgotPasswordRequest(BaseModel):
    """Password reset request payload."""

    email: EmailStr


class ForgotPasswordResponse(BaseModel):
    """Response for forgot-password OTP request workflow."""

    message: str
    expires_in_minutes: int | None = None
    resend_cooldown_seconds: int | None = None
    email_sent: bool | None = None


class VerifyOtpRequest(BaseModel):
    """Verify a 6-digit password reset OTP."""

    email: EmailStr
    otp: str = Field(..., min_length=6, max_length=6, pattern=r"^\d{6}$")


class VerifyOtpResponse(BaseModel):
    """Response confirming valid OTP and issuing short-lived reset authorization token."""

    verified: bool
    verification_token: str
    message: str


class ResetPasswordRequest(BaseModel):
    """Reset password payload using verified reset token or email + OTP."""

    email: EmailStr | None = None
    verification_token: str | None = Field(default=None, min_length=10, max_length=256)
    otp: str | None = Field(default=None, min_length=6, max_length=6, pattern=r"^\d{6}$")
    new_password: str = Field(..., min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def check_new_password(cls, value: str) -> str:
        return _validate_password_strength(value)


class ChangePasswordRequest(BaseModel):
    """Change password payload for logged-in user."""

    current_password: str = Field(..., min_length=1, max_length=72)
    new_password: str = Field(..., min_length=8, max_length=72)

    @field_validator("new_password")
    @classmethod
    def check_new_password(cls, value: str) -> str:
        return _validate_password_strength(value)


class SessionRead(BaseModel):
    """Active or historical login session summary."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_agent: str | None = None
    ip_address: str | None = None
    is_revoked: bool
    is_current: bool = False
    expires_at: datetime
    created_at: datetime


class MessageResponse(BaseModel):
    """Simple status message response."""

    message: str
