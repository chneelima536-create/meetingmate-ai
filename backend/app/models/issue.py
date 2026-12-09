"""ORM model for Phase 8 intelligent meeting issue and unwanted content detection."""

from datetime import datetime, timezone
from sqlalchemy import DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class MeetingIssue(Base):
    """Detected quality, technical, safety, or conversation issue linked to a meeting/recording."""

    __tablename__ = "meeting_issues"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    meeting_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("meetings.id", ondelete="SET NULL"), index=True, nullable=True
    )
    recording_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("recordings.id", ondelete="CASCADE"), index=True, nullable=True
    )
    transcript_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("transcripts.id", ondelete="CASCADE"), index=True, nullable=True
    )
    segment_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("transcript_segments.id", ondelete="SET NULL"), index=True, nullable=True
    )
    created_by_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    category: Mapped[str] = mapped_column(String(48), index=True, nullable=False)
    severity: Mapped[str] = mapped_column(String(20), default="medium", index=True, nullable=False)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    explanation: Mapped[str] = mapped_column(Text, nullable=False)
    evidence_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    speaker_label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    timestamp: Mapped[str] = mapped_column(String(32), default="00:00", nullable=False)
    sensitivity: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)
    detection_source: Mapped[str] = mapped_column(String(32), default="rule", nullable=False)
    status: Mapped[str] = mapped_column(
        String(20), default="open", index=True, nullable=False
    )  # open | dismissed | resolved
    resolution_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolved_by_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    meeting = relationship("Meeting")
    recording = relationship("Recording")
    segment = relationship("TranscriptSegment")
    resolved_by = relationship("User", foreign_keys=[resolved_by_id])
