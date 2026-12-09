"""Health check and system status endpoints."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.database.connection import check_db_connection, get_db

router = APIRouter(tags=["Health"])


@router.get("/")
def read_root() -> dict[str, str]:
    """Basic root endpoint confirming API availability."""
    settings = get_settings()
    return {
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "message": "MeetMind AI Backend API is running. Visit /docs for interactive API docs.",
    }


@router.get("/api/health")
def health_check(db: Session = Depends(get_db)) -> dict:
    """Verify API and database connectivity."""
    settings = get_settings()
    db_status = check_db_connection(db)
    return {
        "status": "ok",
        "app": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "environment": settings.ENVIRONMENT,
        "database": db_status,
        "phase": 1,
    }
