"""Phase 10-14 security, rate limiting, SQLite backup, and duration-guard tests."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from app.core.config import get_settings
from app.database.base import Base
from app.database.connection import get_db
from app.main import app as fastapi_app
from app.models.audit import AuditLog
from app.models.meeting import Meeting


@pytest.fixture()
def test_client(tmp_path: Path):
    """Isolated SQLite DB and backup directory per test."""
    db_file = tmp_path / "test_hardening.db"
    test_engine = create_engine(
        f"sqlite:///{db_file.as_posix()}",
        connect_args={"check_same_thread": False},
    )

    @event.listens_for(test_engine, "connect")
    def _enable_fk(dbapi_connection, _record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()

    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=test_engine)
    import app.models  # noqa: F401

    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    settings = get_settings()
    orig_db_url = settings.DATABASE_URL
    orig_backup_dir = settings.BACKUP_DIR
    orig_auth_limit = settings.RATE_LIMIT_AUTH_PER_MINUTE
    orig_max_dur = settings.MAX_MEETING_DURATION_MINUTES

    settings.DATABASE_URL = f"sqlite:///{db_file.as_posix()}"
    settings.BACKUP_DIR = str(tmp_path / "backups")

    fastapi_app.dependency_overrides[get_db] = override_get_db
    with TestClient(fastapi_app) as client:
        yield client, TestingSessionLocal, tmp_path

    fastapi_app.dependency_overrides.clear()
    settings.DATABASE_URL = orig_db_url
    settings.BACKUP_DIR = orig_backup_dir
    settings.RATE_LIMIT_AUTH_PER_MINUTE = orig_auth_limit
    settings.MAX_MEETING_DURATION_MINUTES = orig_max_dur
    test_engine.dispose()


def test_security_headers_rate_limiting_backup_and_duration_guard(test_client) -> None:
    """Verify security headers, rate limiting 429, SQLite backup API, and max-duration analytics flag."""
    client, session_factory, tmp_path = test_client

    # 1. Browser security headers present on API responses
    health = client.get("/api/health")
    assert health.status_code == 200
    assert health.headers.get("X-Content-Type-Options") == "nosniff"
    assert health.headers.get("X-Frame-Options") == "DENY"
    assert health.headers.get("Referrer-Policy") == "strict-origin-when-cross-origin"
    assert "camera=(self)" in (health.headers.get("Permissions-Policy") or "")

    # 2. Register user and test online SQLite database backup + listing + AuditLog
    reg = client.post(
        "/api/auth/register",
        json={
            "full_name": "Sec Admin",
            "email": "secadmin@meetmind.ai",
            "password": "Password123",
            "preferred_language": "en",
        },
    )
    assert reg.status_code == 201
    token = reg.json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    bkp = client.post("/api/audit-logs/backup", headers=headers)
    assert bkp.status_code == 201
    bkp_data = bkp.json()
    backup_path = Path(bkp_data["path"])
    assert backup_path.is_file()
    assert backup_path.read_bytes()[:15] == b"SQLite format 3"

    listed = client.get("/api/audit-logs/backups", headers=headers)
    assert listed.status_code == 200
    assert any(item["filename"] == bkp_data["filename"] for item in listed.json()["backups"])

    with session_factory() as db:
        assert (
            db.query(AuditLog)
            .filter(AuditLog.action == "system.backup", AuditLog.resource_id == bkp_data["filename"])
            .first()
            is not None
        )

    # 3. Long meeting duration limit reflected in analytics
    settings = get_settings()
    settings.MAX_MEETING_DURATION_MINUTES = 60
    mtg = client.post(
        "/api/meetings",
        headers=headers,
        json={"title": "Marathon Architecture Sync", "start_immediately": True},
    ).json()
    with session_factory() as db:
        row = db.query(Meeting).filter(Meeting.id == mtg["id"]).first()
        row.started_at = datetime.now(timezone.utc) - timedelta(minutes=90)
        row.ended_at = datetime.now(timezone.utc)
        row.status = "completed"
        db.commit()

    analytics = client.get(f"/api/meetings/{mtg['meeting_code']}/analytics", headers=headers)
    assert analytics.status_code == 200
    assert analytics.json()["max_duration_minutes"] == 60
    assert analytics.json()["exceeds_max_duration"] is True

    # 4. Sliding-window rate limit: /api/auth/languages stays in general bucket while auth endpoints enforce limit
    orig_auth_limit = settings.RATE_LIMIT_AUTH_PER_MINUTE
    settings.RATE_LIMIT_AUTH_PER_MINUTE = 3
    try:
        rl_headers = {"X-Enforce-RateLimit": "1"}
        lang_statuses = [client.get("/api/auth/languages", headers=rl_headers).status_code for _ in range(5)]
        assert lang_statuses == [200, 200, 200, 200, 200]

        login_payload = {"email": "secadmin@meetmind.ai", "password": "WrongPassword123"}
        auth_statuses = [
            client.post("/api/auth/login", json=login_payload, headers=rl_headers).status_code
            for _ in range(3)
        ]
        assert auth_statuses == [401, 401, 401]
        throttled = client.post("/api/auth/login", json=login_payload, headers=rl_headers)
        assert throttled.status_code == 429
        assert "Retry-After" in throttled.headers
    finally:
        settings.RATE_LIMIT_AUTH_PER_MINUTE = orig_auth_limit
