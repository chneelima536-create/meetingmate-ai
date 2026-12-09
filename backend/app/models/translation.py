"""ORM model for persisted, non-destructive multilingual translations."""

from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column

from app.database.base import Base


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class ContentTranslation(Base):
    """
    Stores translated copies of transcripts, segments, summaries, tasks, issue reports,
    and chatbot responses separately from the immutable original content.
    """

    __tablename__ = "content_translations"
    __table_args__ = (
        UniqueConstraint(
            "entity_type",
            "entity_id",
            "target_language",
            name="uq_content_translation_entity_lang",
        ),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    entity_type: Mapped[str] = mapped_column(
        String(40), index=True, nullable=False
    )  # transcript | transcript_segment | summary | action_item | issue_report | chat_message | text
    entity_id: Mapped[int] = mapped_column(Integer, index=True, nullable=False)
    recording_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("recordings.id", ondelete="CASCADE"), index=True, nullable=True
    )
    meeting_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("meetings.id", ondelete="CASCADE"), index=True, nullable=True
    )
    created_by_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    source_language: Mapped[str] = mapped_column(String(20), default="auto", nullable=False)
    target_language: Mapped[str] = mapped_column(String(20), index=True, nullable=False)
    source_hash: Mapped[str] = mapped_column(String(64), nullable=False)
    translated_payload_json: Mapped[str] = mapped_column(Text, nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )
