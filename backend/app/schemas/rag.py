"""Pydantic schemas for Phase 6 Semantic Search, Vector Indexing, and RAG Chatbot."""

from datetime import datetime
from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.languages import SUPPORTED_LANGUAGE_CODES

SOURCE_TYPES = {
    "transcript",
    "summary",
    "minutes",
    "discussion_point",
    "decision",
    "action_item",
}


def _validate_chat_lang(value: str | None) -> str:
    if value is None or not value.strip():
        return "auto"
    code = value.strip().lower()
    if code != "auto" and code not in SUPPORTED_LANGUAGE_CODES:
        raise ValueError(f"Unsupported language '{value}'.")
    return code


class SemanticSearchRequest(BaseModel):
    """Semantic search query across authorized meetings, transcripts, summaries, decisions, and tasks."""

    query: str = Field(..., min_length=1, max_length=1000)
    top_k: int = Field(default=8, ge=1, le=30)
    source_types: list[str] | None = None
    meeting_id: int | None = None
    recording_id: int | None = None

    @field_validator("query")
    @classmethod
    def clean_query(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Search query cannot be empty.")
        return cleaned

    @field_validator("source_types")
    @classmethod
    def validate_source_types(cls, value: list[str] | None) -> list[str] | None:
        if not value:
            return None
        cleaned = [v.strip().lower() for v in value if v and v.strip()]
        invalid = [v for v in cleaned if v not in SOURCE_TYPES]
        if invalid:
            raise ValueError(f"Unsupported source_types: {', '.join(invalid)}")
        return cleaned or None


class SearchHitRead(BaseModel):
    """Ranked semantic search hit with meeting citation and snippet."""

    chunk_id: str
    source_type: str
    score: float
    text: str
    snippet: str
    meeting_id: int | None = None
    meeting_title: str | None = None
    meeting_code: str | None = None
    recording_id: int | None = None
    recording_title: str | None = None
    summary_id: int | None = None
    task_id: int | None = None
    speaker: str | None = None
    timestamp: str | None = None
    language: str | None = None


class SemanticSearchResponse(BaseModel):
    """Semantic search result set with index backend metadata."""

    query: str
    total_hits: int
    backend: str
    embedding_model: str
    hits: list[SearchHitRead]


class RagIndexStatusRead(BaseModel):
    """Current user's indexed knowledge status in the vector store."""

    backend: str
    embedding_model: str
    total_chunks: int
    counts_by_type: dict[str, int] = {}


class RagReindexResponse(BaseModel):
    """Summary of a full user-scoped vector re-index run."""

    indexed_chunks: int
    backend: str
    embedding_model: str
    counts_by_type: dict[str, int] = {}


class ChatSessionCreate(BaseModel):
    """Create a new RAG chatbot conversation session."""

    title: str | None = Field(default=None, max_length=200)
    meeting_id: int | None = None
    recording_id: int | None = None
    language: str = Field(default="auto")

    @field_validator("language")
    @classmethod
    def check_lang(cls, value: str) -> str:
        return _validate_chat_lang(value)


class ChatMessageRead(BaseModel):
    """Serialized conversation turn with grounded meeting citations."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    session_id: int
    role: Literal["user", "assistant"]
    content: str
    language: str | None = None
    citations: list[SearchHitRead] = []
    retrieved_count: int = 0
    model_name: str | None = None
    created_at: datetime


class ChatSessionRead(BaseModel):
    """Conversation session summary metadata."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    title: str
    meeting_id: int | None = None
    meeting_title: str | None = None
    meeting_code: str | None = None
    recording_id: int | None = None
    recording_title: str | None = None
    language: str
    message_count: int = 0
    created_at: datetime
    updated_at: datetime


class ChatSessionDetailRead(ChatSessionRead):
    """Full conversation session including ordered message history."""

    messages: list[ChatMessageRead] = []


class RagChatRequest(BaseModel):
    """Ask a question to the MeetMind RAG Chatbot."""

    message: str = Field(..., min_length=1, max_length=4000)
    session_id: int | None = None
    meeting_id: int | None = None
    recording_id: int | None = None
    language: str = Field(default="auto")
    top_k: int = Field(default=6, ge=1, le=20)
    source_types: list[str] | None = None

    @field_validator("message")
    @classmethod
    def clean_message(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Message cannot be empty.")
        return cleaned

    @field_validator("language")
    @classmethod
    def check_lang(cls, value: str) -> str:
        return _validate_chat_lang(value)


class RagChatResponse(BaseModel):
    """Chatbot response containing updated session info, assistant turn, and citations."""

    session: ChatSessionRead
    user_message: ChatMessageRead
    assistant_message: ChatMessageRead
    backend: str
    embedding_model: str
