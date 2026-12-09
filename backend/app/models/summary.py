"""ORM models for Phase 5 AI meeting summaries, minutes, decisions, and action items."""

from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


def utc_now() -> datetime:
    """Return timezone-aware UTC timestamp."""
    return datetime.now(timezone.utc)


class MeetingSummary(Base):
    """AI-generated summary, formal minutes, discussion points, and detected decisions."""

    __tablename__ = "meeting_summaries"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    recording_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("recordings.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    transcript_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("transcripts.id", ondelete="CASCADE"), unique=True, index=True, nullable=False
    )
    meeting_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("meetings.id", ondelete="SET NULL"), index=True, nullable=True
    )
    created_by_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    summary_format: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)
    language: Mapped[str] = mapped_column(String(20), default="en", nullable=False)
    executive_summary: Mapped[str] = mapped_column(Text, nullable=False)
    short_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    detailed_summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    meeting_minutes: Mapped[str] = mapped_column(Text, nullable=False)
    discussion_points_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    decisions_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    unresolved_questions_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    follow_up_agenda_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    participants_json: Mapped[str] = mapped_column(Text, default="[]", nullable=False)
    model_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="completed", index=True, nullable=False)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    generated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    recording = relationship("Recording")
    transcript = relationship("Transcript")
    meeting = relationship("Meeting")
    created_by = relationship("User", foreign_keys=[created_by_id])
    action_items: Mapped[list["ActionItem"]] = relationship(
        "ActionItem",
        back_populates="summary",
        order_by="ActionItem.id",
        cascade="all, delete-orphan",
    )
    decision_records: Mapped[list["Decision"]] = relationship(
        "Decision",
        back_populates="summary",
        order_by="Decision.id",
        cascade="all, delete-orphan",
    )


class Decision(Base):
    """Normalized meeting decision record linked to a summary and optional meeting."""

    __tablename__ = "decisions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    summary_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("meeting_summaries.id", ondelete="CASCADE"), index=True, nullable=False
    )
    meeting_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("meetings.id", ondelete="SET NULL"), index=True, nullable=True
    )
    decision_text: Mapped[str] = mapped_column(String(1000), nullable=False)
    context: Mapped[str | None] = mapped_column(Text, nullable=True)
    owner_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    source_timestamp: Mapped[str | None] = mapped_column(String(32), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)

    summary: Mapped["MeetingSummary"] = relationship("MeetingSummary", back_populates="decision_records")
    meeting = relationship("Meeting")


class ActionItem(Base):
    """Extracted or manually created meeting task with assignee and deadline tracking."""

    __tablename__ = "action_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    summary_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("meeting_summaries.id", ondelete="CASCADE"), index=True, nullable=True
    )
    meeting_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("meetings.id", ondelete="SET NULL"), index=True, nullable=True
    )
    recording_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("recordings.id", ondelete="SET NULL"), index=True, nullable=True
    )
    owner_user_id: Mapped[int] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="CASCADE"), index=True, nullable=False
    )
    assignee_user_id: Mapped[int | None] = mapped_column(
        Integer, ForeignKey("users.id", ondelete="SET NULL"), index=True, nullable=True
    )
    assignee_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    title: Mapped[str] = mapped_column(String(250), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    priority: Mapped[str] = mapped_column(String(20), default="medium", nullable=False)  # low | medium | high
    status: Mapped[str] = mapped_column(
        String(20), default="pending", index=True, nullable=False
    )  # pending | in_progress | completed
    due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True, nullable=True)
    source_quote: Mapped[str | None] = mapped_column(Text, nullable=True)
    source_timestamp: Mapped[str | None] = mapped_column(String(32), nullable=True)
    is_ai_generated: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_confirmed: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    summary: Mapped["MeetingSummary | None"] = relationship("MeetingSummary", back_populates="action_items")
    meeting = relationship("Meeting")
    recording = relationship("Recording")
    owner = relationship("User", foreign_keys=[owner_user_id])
    assignee_user = relationship("User", foreign_keys=[assignee_user_id])
