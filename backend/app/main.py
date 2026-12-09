"""FastAPI application entrypoint for MeetMind AI."""

import asyncio
from contextlib import asynccontextmanager, suppress
import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import get_settings
from app.core.middleware import RateLimitMiddleware, SecurityHeadersMiddleware
from app.database.connection import SessionLocal, init_db
from app.routers import (
    audit,
    auth,
    dashboard,
    health,
    issues,
    meetings,
    notifications,
    rag,
    recordings,
    reminders,
    summaries,
    tasks,
    transcription,
    translations,
    tts,
    users,
)
from app.services import reminder_service, transcription_service
from app.websocket import signaling

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)s | %(name)s | %(message)s",
)
logger = logging.getLogger("meetmind")

settings = get_settings()

# Ensure upload directories exist before mounting static routes
uploads_root = Path(settings.UPLOAD_DIR)
(uploads_root / "avatars").mkdir(parents=True, exist_ok=True)


async def _reminder_scheduler_loop() -> None:
    """Reliable server-side background scheduler for deadline & overdue task reminders."""
    interval = max(15, int(settings.REMINDER_POLL_INTERVAL_SECONDS or 60))
    while True:
        try:
            with SessionLocal() as db:
                reminder_service.scan_and_dispatch_reminders(db)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Background reminder scan failed: %s", exc)
        await asyncio.sleep(interval)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Initialize database and application resources on startup."""
    logger.info("Starting %s v%s (%s)", settings.APP_NAME, settings.APP_VERSION, settings.ENVIRONMENT)
    if (
        settings.ENVIRONMENT.lower() == "production"
        and settings.SECRET_KEY == "change-this-secret-key-before-production"
    ):
        logger.warning("SECURITY WARNING: Default SECRET_KEY is active in production mode! Set a strong SECRET_KEY env var.")
    init_db()
    with SessionLocal() as startup_db:
        recovered = transcription_service.recover_stalled_transcription_jobs(startup_db)
        if recovered:
            logger.warning("Recovered %s stalled background transcription record(s) from prior run.", recovered)
    logger.info("Database initialized successfully")
    reminder_task = asyncio.create_task(_reminder_scheduler_loop())
    try:
        yield
    finally:
        reminder_task.cancel()
        with suppress(asyncio.CancelledError):
            await reminder_task
        logger.info("Shutting down %s", settings.APP_NAME)


app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="Intelligent Meetings. Meaningful Insights. Automated Actions.",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_origin_regex=settings.CORS_ORIGIN_REGEX.strip() or None,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.add_middleware(SecurityHeadersMiddleware)
app.add_middleware(RateLimitMiddleware)


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Return a safe JSON error response for unhandled exceptions."""
    logger.exception("Unhandled error on %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "An internal server error occurred."},
    )


app.mount("/uploads", StaticFiles(directory=str(uploads_root)), name="uploads")

app.include_router(health.router)
app.include_router(auth.router)
app.include_router(users.router)
app.include_router(dashboard.router)
app.include_router(meetings.router)
app.include_router(recordings.router)
app.include_router(transcription.router)
app.include_router(summaries.router)
app.include_router(tasks.router)
app.include_router(translations.router)
app.include_router(tts.router)
app.include_router(issues.router)
app.include_router(notifications.router)
app.include_router(reminders.router)
app.include_router(rag.router)
app.include_router(audit.router)
app.include_router(signaling.router)
