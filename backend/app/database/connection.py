"""SQLAlchemy engine, session factory, and SQLite/PostgreSQL setup."""

from collections.abc import Generator
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings
from app.database.base import Base

settings = get_settings()

raw_database_url = settings.DATABASE_URL.strip()
if raw_database_url.startswith("postgres://"):
    raw_database_url = raw_database_url.replace("postgres://", "postgresql://", 1)

is_sqlite = raw_database_url.startswith("sqlite")
connect_args = {"check_same_thread": False} if is_sqlite else {}

engine = create_engine(
    raw_database_url,
    connect_args=connect_args,
    pool_pre_ping=True,
    echo=False,
)


@event.listens_for(Engine, "connect")
def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
    """Enable SQLite foreign key constraints on every connection."""
    if is_sqlite:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine)


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency that provides a scoped database session."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def _ensure_sqlite_columns() -> None:
    """Safely add newly introduced columns to existing SQLite tables without data loss."""
    if not is_sqlite:
        return
    migrations = [
        ("user_preferences", "reminder_lead_hours", "INTEGER NOT NULL DEFAULT 24"),
        ("user_preferences", "issue_sensitivity", "VARCHAR(20) NOT NULL DEFAULT 'medium'"),
        ("user_preferences", "custom_flagged_terms", "TEXT"),
        ("user_preferences", "summary_output_language", "VARCHAR(16) NOT NULL DEFAULT 'auto'"),
        ("user_preferences", "translation_source_language", "VARCHAR(16) NOT NULL DEFAULT 'auto'"),
        ("user_preferences", "translation_target_language", "VARCHAR(16) NOT NULL DEFAULT 'en'"),
        ("user_preferences", "auto_detect_language", "BOOLEAN NOT NULL DEFAULT 1"),
        ("transcripts", "detected_language_confidence", "FLOAT"),
        ("transcripts", "language_detection_uncertain", "BOOLEAN NOT NULL DEFAULT 0"),
        ("transcripts", "detected_languages_json", "TEXT"),
        ("transcripts", "status_message", "VARCHAR(255)"),
        ("password_reset_tokens", "verify_token_hash", "VARCHAR(128)"),
        ("password_reset_tokens", "attempts", "INTEGER NOT NULL DEFAULT 0"),
        ("password_reset_tokens", "max_attempts", "INTEGER NOT NULL DEFAULT 5"),
        ("password_reset_tokens", "verified_at", "DATETIME"),
        ("transcript_segments", "detected_language", "VARCHAR(20)"),
        ("processing_jobs", "job_uuid", "VARCHAR(64)"),
        ("processing_jobs", "status_message", "VARCHAR(255)"),
        ("meeting_summaries", "short_summary", "TEXT"),
        ("meeting_summaries", "detailed_summary", "TEXT"),
        ("meeting_summaries", "follow_up_agenda_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("transcripts", "status_message", "TEXT"),
        ("processing_jobs", "job_uuid", "VARCHAR(64)"),
        ("processing_jobs", "status_message", "TEXT"),
    ]
    with engine.begin() as conn:
        for table, column, ddl in migrations:
            rows = conn.execute(text(f"PRAGMA table_info({table})")).fetchall()
            existing_cols = {row[1] for row in rows}
            if existing_cols and column not in existing_cols:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


def init_db() -> None:
    """Create database tables registered on Base metadata."""
    import app.models  # noqa: F401 - register ORM models before create_all

    Base.metadata.create_all(bind=engine)
    _ensure_sqlite_columns()


def check_db_connection(db: Session) -> dict[str, str]:
    """Execute a lightweight query to verify database connectivity."""
    db.execute(text("SELECT 1"))
    return {
        "status": "connected",
        "dialect": engine.dialect.name,
    }
