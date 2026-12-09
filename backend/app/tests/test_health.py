"""Phase 1 smoke tests for MeetMind AI backend and SQLite connection."""

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import app

client = TestClient(app)


def test_root_endpoint() -> None:
    """Root endpoint should return app metadata."""
    response = client.get("/")
    assert response.status_code == 200
    data = response.json()
    assert data["app"] == "MeetMind AI"


def test_health_endpoint_and_sqlite() -> None:
    """Health endpoint should verify live SQLite database connectivity."""
    response = client.get("/api/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "ok"
    assert data["phase"] == 1
    assert data["database"]["status"] == "connected"
    assert data["database"]["dialect"] == "sqlite"


def test_production_cors_configuration() -> None:
    """Production settings parse comma-separated CORS_ORIGINS without forcing dev localhost defaults."""
    prod = Settings(
        ENVIRONMENT="production",
        FRONTEND_URL="https://meetmind.vercel.app/",
        CORS_ORIGINS="https://app.meetmind.ai, https://preview.meetmind.ai/",
    )
    assert prod.cors_origins == [
        "https://meetmind.vercel.app",
        "https://app.meetmind.ai",
        "https://preview.meetmind.ai",
    ]
