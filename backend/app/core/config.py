"""Application configuration loaded from environment variables."""

from functools import lru_cache
from pathlib import Path
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]
ROOT_DIR = BACKEND_DIR.parent


class Settings(BaseSettings):
    """Centralized configuration for MeetMind AI backend."""

    APP_NAME: str = "MeetMind AI"
    APP_VERSION: str = "0.1.0"
    ENVIRONMENT: str = "development"
    DEBUG: bool = True

    # Database (SQLite for local dev; swap to PostgreSQL URL for production)
    DATABASE_URL: str = f"sqlite:///{(BACKEND_DIR / 'meetmind.db').as_posix()}"

    # Security & CORS
    SECRET_KEY: str = "change-this-secret-key-before-production"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 1440  # 24 hours
    RESET_TOKEN_EXPIRE_MINUTES: int = 5
    OTP_RESEND_COOLDOWN_SECONDS: int = 60
    OTP_MAX_ATTEMPTS: int = 5
    FRONTEND_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = ""
    CORS_ORIGIN_REGEX: str = ""

    # File Storage
    UPLOAD_DIR: str = str(BACKEND_DIR / "uploads")
    MAX_AVATAR_SIZE_BYTES: int = 2 * 1024 * 1024  # 2 MB
    MAX_UPLOAD_SIZE_MB: int = 1024
    TRANSCRIPTION_CHUNK_SECONDS: int = 300  # 5 minutes per audio chunk

    # Generative AI (Groq Cloud API) - model names kept configurable
    GROQ_API_KEY: str = ""
    GROQ_CHAT_MODEL: str = "openai/gpt-oss-120b"
    GROQ_STT_MODEL: str = "whisper-large-v3-turbo"

    # Vector Database & Hugging Face Embeddings
    CHROMA_DB_PATH: str = str(BACKEND_DIR / "chroma_db")
    VECTOR_DB_BACKEND: str = "auto"  # auto | numpy_sqlite | usearch | chromadb | faiss
    HF_EMBEDDING_MODEL: str = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"
    HF_API_TOKEN: str = ""

    # WebRTC ICE (STUN / TURN) Configuration
    STUN_URLS: str = "stun:stun.l.google.com:19302,stun:stun1.l.google.com:19302"
    TURN_URL: str = ""
    TURN_USERNAME: str = ""
    TURN_CREDENTIAL: str = ""

    # Phase 7: Smart Reminders & Optional SMTP Email Notifications
    REMINDER_POLL_INTERVAL_SECONDS: int = 60
    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    SMTP_FROM_EMAIL: str = "noreply@meetmind.ai"
    SMTP_USE_TLS: bool = True

    # Phase 11: Security, Rate Limiting & Long Meeting Limits
    RATE_LIMIT_ENABLED: bool = True
    RATE_LIMIT_GENERAL_PER_MINUTE: int = 240
    RATE_LIMIT_AUTH_PER_MINUTE: int = 30
    RATE_LIMIT_AI_PER_MINUTE: int = 40
    MAX_MEETING_DURATION_MINUTES: int = 240
    BACKUP_DIR: str = str(BACKEND_DIR / "backups")

    model_config = SettingsConfigDict(
        env_file=(str(BACKEND_DIR / ".env"), str(ROOT_DIR / ".env")),
        env_file_encoding="utf-8",
        case_sensitive=True,
        extra="ignore",
    )

    @property
    def cors_origins(self) -> list[str]:
        """Allowed frontend origins for CORS."""
        origins = [self.FRONTEND_URL.rstrip("/")]
        if self.CORS_ORIGINS.strip():
            origins.extend(
                origin.strip().rstrip("/")
                for origin in self.CORS_ORIGINS.split(",")
                if origin.strip()
            )
        if self.ENVIRONMENT.lower() != "production":
            origins.extend(["http://localhost:5173", "http://127.0.0.1:5173"])
        # Preserve order while deduplicating
        return list(dict.fromkeys(o for o in origins if o))

    @property
    def ice_servers(self) -> list[dict]:
        """Build RTCIceServer configuration from STUN and optional TURN env vars."""
        servers: list[dict] = []
        stun_list = [u.strip() for u in self.STUN_URLS.split(",") if u.strip()]
        if stun_list:
            servers.append({"urls": stun_list})
        if self.TURN_URL.strip():
            turn_entry: dict = {"urls": [u.strip() for u in self.TURN_URL.split(",") if u.strip()]}
            if self.TURN_USERNAME.strip():
                turn_entry["username"] = self.TURN_USERNAME.strip()
            if self.TURN_CREDENTIAL.strip():
                turn_entry["credential"] = self.TURN_CREDENTIAL.strip()
            servers.append(turn_entry)
        return servers


@lru_cache
def get_settings() -> Settings:
    """Return cached application settings instance."""
    return Settings()
