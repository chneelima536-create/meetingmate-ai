"""Pydantic schemas for Text-to-Audio (TTS) synthesis."""

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.languages import validate_supported_language


class TtsVoiceOption(BaseModel):
    """Neural TTS voice metadata for a language + gender pair."""

    voice_id: str
    label: str
    gender: Literal["female", "male"]


class TtsLanguageVoices(BaseModel):
    """Voice mapping for a supported language."""

    code: str
    name: str
    native_name: str
    voices: list[TtsVoiceOption]


class TtsGenerateRequest(BaseModel):
    """Payload for generating MP3 speech from text."""

    text: str = Field(..., min_length=1, max_length=50000)
    title: str | None = Field(default=None, max_length=200)
    language: str = Field(default="en")
    gender: Literal["female", "male"] = "female"
    voice_name: str | None = Field(default=None, max_length=120)
    speed: float = Field(default=1.0, ge=0.5, le=2.0)

    @field_validator("text")
    @classmethod
    def check_non_empty_text(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Input text cannot be empty.")
        return cleaned

    @field_validator("language")
    @classmethod
    def check_language(cls, value: str) -> str:
        checked = validate_supported_language(value, allow_auto=False)
        if not checked:
            raise ValueError("Language code cannot be empty.")
        return checked


class TtsConversionRead(BaseModel):
    """Serialized Text-to-Audio conversion item."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    title: str
    input_text: str
    language: str
    voice_name: str
    voice_gender: str
    speed_rate: float
    chunk_count: int
    file_size_bytes: int
    duration_seconds: float | None = None
    status: str
    error_message: str | None = None
    created_at: datetime
    updated_at: datetime
