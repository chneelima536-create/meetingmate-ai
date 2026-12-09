"""Pydantic schemas for Phase 9 Multilingual Translation & Side-by-Side Views."""

from datetime import datetime
from typing import Any
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.languages import validate_supported_language


class TranslateTextRequest(BaseModel):
    """Translate arbitrary text or a list of sections."""

    text: str | None = Field(default=None, max_length=25000)
    texts: list[str] | None = None
    source_language: str = Field(default="auto")
    target_language: str

    @field_validator("source_language")
    @classmethod
    def check_source(cls, value: str) -> str:
        return validate_supported_language(value, allow_auto=True) or "auto"

    @field_validator("target_language")
    @classmethod
    def check_target(cls, value: str) -> str:
        checked = validate_supported_language(value, allow_auto=False)
        if not checked:
            raise ValueError("target_language is required.")
        return checked


class TranslateTextResponse(BaseModel):
    """Translated text or list response."""

    source_language: str
    target_language: str
    translated_text: str | None = None
    translated_texts: list[str] = []
    model_name: str | None = None


class TranslationTargetRequest(BaseModel):
    """Request to translate a saved entity into target_language without overwriting original."""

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


class ContentTranslationRead(BaseModel):
    """Serialized separately stored translation record."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    entity_type: str
    entity_id: int
    recording_id: int | None = None
    meeting_id: int | None = None
    source_language: str
    target_language: str
    payload: dict[str, Any] = {}
    cached: bool = False
    model_name: str | None = None
    created_at: datetime
    updated_at: datetime


class SideBySideSummaryResponse(BaseModel):
    """Side-by-side original and translated summary comparison."""

    summary_id: int
    recording_id: int
    original_language: str
    target_language: str
    original: dict[str, Any]
    translated: dict[str, Any]
    available_languages: list[str] = []
    cached: bool = False
    model_name: str | None = None
