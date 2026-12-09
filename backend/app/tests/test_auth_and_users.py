"""Comprehensive Phase 2 backend tests for auth, profile, preferences, and dashboard."""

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
from app.models.user import PasswordResetToken, User
from app.routers import auth as auth_router
from app.services import email_service


@pytest.fixture()
def test_client(tmp_path: Path):
    """Create an isolated SQLite database and TestClient per test."""
    db_file = tmp_path / "test_meetmind.db"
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

    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    # Point upload dir to tmp_path so tests never touch workspace uploads
    settings = get_settings()
    original_upload_dir = settings.UPLOAD_DIR
    settings.UPLOAD_DIR = str(tmp_path / "uploads")
    (tmp_path / "uploads" / "avatars").mkdir(parents=True, exist_ok=True)

    fastapi_app.dependency_overrides[get_db] = override_get_db
    with TestClient(fastapi_app) as client:
        yield client, TestingSessionLocal

    fastapi_app.dependency_overrides.clear()
    settings.UPLOAD_DIR = original_upload_dir
    test_engine.dispose()


def _register_sample_user(client: TestClient, email: str = "ananya@meetmind.ai", lang: str = "te"):
    return client.post(
        "/api/auth/register",
        json={
            "full_name": "Ananya Rao",
            "email": email,
            "password": "Password123",
            "preferred_language": lang,
        },
    )


def test_supported_languages_list(test_client) -> None:
    client, _ = test_client
    res = client.get("/api/auth/languages")
    assert res.status_code == 200
    codes = {lang["code"] for lang in res.json()["languages"]}
    assert {"en", "te", "hi", "ta"}.issubset(codes)


def test_register_login_and_duplicate_email(test_client) -> None:
    client, session_factory = test_client

    reg = _register_sample_user(client)
    assert reg.status_code == 201
    data = reg.json()
    assert data["access_token"]
    assert data["user"]["email"] == "ananya@meetmind.ai"
    assert data["user"]["preferred_language"] == "te"
    assert data["user"]["preferences"]["interface_language"] == "te"

    # Verify password is stored hashed, not plaintext
    with session_factory() as db:
        db_user = db.query(User).filter(User.email == "ananya@meetmind.ai").first()
        assert db_user is not None
        assert db_user.hashed_password != "Password123"
        assert db_user.hashed_password.startswith("$2")

    # Duplicate email fails with 409
    dup = _register_sample_user(client)
    assert dup.status_code == 409

    # Login succeeds
    login_ok = client.post(
        "/api/auth/login",
        json={"email": "ananya@meetmind.ai", "password": "Password123"},
    )
    assert login_ok.status_code == 200
    assert login_ok.json()["access_token"]

    # Wrong password rejected
    login_bad = client.post(
        "/api/auth/login",
        json={"email": "ananya@meetmind.ai", "password": "WrongPassword1"},
    )
    assert login_bad.status_code == 401


def test_protected_routes_and_logout_revocation(test_client) -> None:
    client, _ = test_client

    assert client.get("/api/users/me").status_code == 401
    assert client.get("/api/dashboard/overview").status_code == 401

    token = _register_sample_user(client).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    me = client.get("/api/users/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["full_name"] == "Ananya Rao"

    dash = client.get("/api/dashboard/overview", headers=headers)
    assert dash.status_code == 200
    assert dash.json()["stats"]["active_sessions"] == 1
    assert len(dash.json()["activity_series"]) == 7

    sessions = client.get("/api/auth/sessions", headers=headers)
    assert sessions.status_code == 200
    assert len(sessions.json()) == 1
    assert sessions.json()[0]["is_current"] is True

    logout = client.post("/api/auth/logout", headers=headers)
    assert logout.status_code == 200

    # Token must now be rejected because session was revoked
    assert client.get("/api/users/me", headers=headers).status_code == 401


def test_profile_preferences_and_avatar_upload(test_client) -> None:
    client, _ = test_client
    token = _register_sample_user(client, email="vikram@meetmind.ai", lang="hi").json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Update profile
    upd = client.put(
        "/api/users/me",
        headers=headers,
        json={
            "full_name": "Vikram Sharma",
            "job_title": "AI Architect",
            "bio": "Building multilingual meeting workflows",
            "preferred_language": "ta",
        },
    )
    assert upd.status_code == 200
    assert upd.json()["full_name"] == "Vikram Sharma"
    assert upd.json()["job_title"] == "AI Architect"
    assert upd.json()["preferred_language"] == "ta"

    # Update preferences independently
    pref = client.put(
        "/api/users/me/preferences",
        headers=headers,
        json={
            "interface_language": "en",
            "meeting_speech_language": "hi",
            "summary_format": "detailed",
            "email_notifications": False,
        },
    )
    assert pref.status_code == 200
    assert pref.json()["interface_language"] == "en"
    assert pref.json()["meeting_speech_language"] == "hi"
    assert pref.json()["summary_format"] == "detailed"
    assert pref.json()["email_notifications"] is False

    # Reject invalid avatar upload
    bad_upload = client.post(
        "/api/users/me/avatar",
        headers=headers,
        files={"file": ("evil.txt", b"not-an-image", "text/plain")},
    )
    assert bad_upload.status_code == 400

    # Accept valid PNG magic bytes
    valid_png = b"\x89PNG\r\n\x1a\n" + b"\x00" * 32
    good_upload = client.post(
        "/api/users/me/avatar",
        headers=headers,
        files={"file": ("avatar.png", valid_png, "image/png")},
    )
    assert good_upload.status_code == 200
    assert good_upload.json()["avatar_url"].startswith("/uploads/avatars/user_")

    # Delete avatar
    del_avatar = client.delete("/api/users/me/avatar", headers=headers)
    assert del_avatar.status_code == 200
    assert del_avatar.json()["avatar_url"] is None


def test_forgot_reset_and_change_password(test_client, monkeypatch) -> None:
    client, session_factory = test_client
    auth_router.reset_otp_cooldowns()
    reg = _register_sample_user(client, email="priya@meetmind.ai", lang="en")
    old_token = reg.json()["access_token"]

    sent_emails: list[dict] = []

    def fake_send_otp(to_email: str, full_name: str, otp_code: str, expire_minutes: int = 5) -> bool:
        sent_emails.append({"to": to_email, "name": full_name, "otp": otp_code, "exp": expire_minutes})
        return True

    monkeypatch.setattr(email_service, "send_password_reset_otp_email", fake_send_otp)

    # 1. Request password reset OTP (no OTP/token returned in JSON response)
    forgot = client.post("/api/auth/forgot-password", json={"email": "priya@meetmind.ai"})
    assert forgot.status_code == 200
    f_data = forgot.json()
    assert "dev_reset_token" not in f_data
    assert f_data["expires_in_minutes"] == 5
    assert f_data["resend_cooldown_seconds"] == 60
    assert len(sent_emails) == 1
    otp_code = sent_emails[0]["otp"]
    assert len(otp_code) == 6 and otp_code.isdigit()

    # Verify DB stores SHA-256 hash rather than plaintext OTP
    with session_factory() as db:
        row = db.query(PasswordResetToken).order_by(PasswordResetToken.id.desc()).first()
        assert row is not None
        assert row.token_hash != otp_code
        assert otp_code not in row.token_hash

    # 2. Verify OTP
    ver = client.post(
        "/api/auth/verify-otp",
        json={"email": "priya@meetmind.ai", "otp": otp_code},
    )
    assert ver.status_code == 200
    assert ver.json()["verified"] is True
    v_token = ver.json()["verification_token"]

    # 3. Reset password using verified session token
    reset = client.post(
        "/api/auth/reset-password",
        json={"email": "priya@meetmind.ai", "verification_token": v_token, "new_password": "NewPassword456"},
    )
    assert reset.status_code == 200

    # Verification token & OTP cannot be reused
    reused = client.post(
        "/api/auth/reset-password",
        json={"email": "priya@meetmind.ai", "verification_token": v_token, "new_password": "AnotherPassword789"},
    )
    assert reused.status_code == 400

    # Old JWT session should be revoked
    assert client.get("/api/users/me", headers={"Authorization": f"Bearer {old_token}"}).status_code == 401

    # Login with new password works
    new_login = client.post(
        "/api/auth/login",
        json={"email": "priya@meetmind.ai", "password": "NewPassword456"},
    )
    assert new_login.status_code == 200
    new_token = new_login.json()["access_token"]

    # Change password while logged in
    chg = client.post(
        "/api/users/me/change-password",
        headers={"Authorization": f"Bearer {new_token}"},
        json={"current_password": "NewPassword456", "new_password": "FinalPassword999"},
    )
    assert chg.status_code == 200

    final_login = client.post(
        "/api/auth/login",
        json={"email": "priya@meetmind.ai", "password": "FinalPassword999"},
    )
    assert final_login.status_code == 200


def test_otp_cooldown_expiry_lockout_and_no_email_enumeration(test_client, monkeypatch) -> None:
    """Verify OTP resend cooldown, max-attempts lockout, 5-min expiry, and non-enumerating errors."""
    client, session_factory = test_client
    auth_router.reset_otp_cooldowns()
    _register_sample_user(client, email="otpguard@meetmind.ai", lang="en")

    captured: list[str] = []
    monkeypatch.setattr(
        email_service,
        "send_password_reset_otp_email",
        lambda to_email, full_name, otp_code, expire_minutes=5: captured.append(otp_code) or True,
    )

    # Unknown email returns identical generic 200 & enforces identical 429 cooldown
    unknown1 = client.post("/api/auth/forgot-password", json={"email": "missing@meetmind.ai"})
    assert unknown1.status_code == 200
    assert len(captured) == 0
    unknown2 = client.post("/api/auth/forgot-password", json={"email": "missing@meetmind.ai"})
    assert unknown2.status_code == 429

    # Known email sends OTP once then enforces cooldown 429
    ok1 = client.post("/api/auth/forgot-password", json={"email": "otpguard@meetmind.ai"})
    assert ok1.status_code == 200
    assert len(captured) == 1
    assert ok1.json()["message"] == unknown1.json()["message"]

    ok2 = client.post("/api/auth/forgot-password", json={"email": "otpguard@meetmind.ai"})
    assert ok2.status_code == 429

    # 5 wrong OTP attempts lock out & invalidate the OTP even if right OTP supplied on 6th attempt
    valid_otp = captured[0]
    wrong_otp = "000000" if valid_otp != "000000" else "999999"
    for _ in range(5):
        bad = client.post(
            "/api/auth/verify-otp",
            json={"email": "otpguard@meetmind.ai", "otp": wrong_otp},
        )
        assert bad.status_code == 400

    locked_res = client.post(
        "/api/auth/verify-otp",
        json={"email": "otpguard@meetmind.ai", "otp": valid_otp},
    )
    assert locked_res.status_code == 400

    # Clear cooldown and verify 5-minute expiry rejection
    auth_router.reset_otp_cooldowns()
    ok3 = client.post("/api/auth/forgot-password", json={"email": "otpguard@meetmind.ai"})
    assert ok3.status_code == 200
    new_otp = captured[-1]
    with session_factory() as db:
        row = db.query(PasswordResetToken).order_by(PasswordResetToken.id.desc()).first()
        row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=1)
        db.commit()

    exp_res = client.post(
        "/api/auth/verify-otp",
        json={"email": "otpguard@meetmind.ai", "otp": new_otp},
    )
    assert exp_res.status_code == 400
