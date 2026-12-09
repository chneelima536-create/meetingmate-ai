"""Authentication endpoints: register, login, logout, password reset, and sessions."""

import hmac
import logging
import threading
import time
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.dependencies import ensure_utc, get_current_session, get_current_user
from app.core.languages import SUPPORTED_LANGUAGES
from app.core.security import (
    create_access_token,
    generate_otp_code,
    generate_reset_token,
    hash_otp_code,
    hash_password,
    hash_token,
    verify_password,
)
from app.database.connection import get_db
from app.models.user import PasswordResetToken, User, UserPreference, UserSession
from app.services import audit_service, email_service
from app.schemas.auth import (
    AuthResponse,
    ForgotPasswordRequest,
    ForgotPasswordResponse,
    LoginRequest,
    MessageResponse,
    RegisterRequest,
    ResetPasswordRequest,
    SessionRead,
    UserRead,
    VerifyOtpRequest,
    VerifyOtpResponse,
)

logger = logging.getLogger("meetmind.auth")
router = APIRouter(prefix="/api/auth", tags=["Authentication"])

_OTP_COOLDOWN_LOCK = threading.Lock()
_OTP_COOLDOWN_UNTIL: dict[str, float] = {}


def reset_otp_cooldowns() -> None:
    """Clear in-memory OTP resend cooldown tracker (used in automated tests)."""
    with _OTP_COOLDOWN_LOCK:
        _OTP_COOLDOWN_UNTIL.clear()


def _issue_session_token(user: User, request: Request, db: Session) -> AuthResponse:
    """Create a database-backed session and signed JWT for the user."""
    jti = uuid.uuid4().hex
    access_token, expires_at = create_access_token(user_id=user.id, jti=jti)

    user_agent = (request.headers.get("user-agent") or "")[:255] or None
    ip_address = request.client.host if request.client else None

    session = UserSession(
        user_id=user.id,
        jti=jti,
        user_agent=user_agent,
        ip_address=ip_address,
        expires_at=expires_at,
    )
    db.add(session)
    db.commit()

    # Reload user with preferences for serialization
    refreshed_user = (
        db.query(User)
        .options(joinedload(User.preferences))
        .filter(User.id == user.id)
        .first()
    )
    return AuthResponse(
        access_token=access_token,
        token_type="bearer",
        expires_at=expires_at,
        user=UserRead.model_validate(refreshed_user),
    )


@router.get("/languages")
def list_supported_languages() -> dict[str, list[dict[str, Any]]]:
    """Return all supported interface and meeting languages."""
    return {"languages": SUPPORTED_LANGUAGES}


@router.post("/register", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
def register_user(
    payload: RegisterRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthResponse:
    """Register a new user account with hashed password and initial preferences."""
    normalized_email = payload.email.strip().lower()
    existing = db.query(User).filter(User.email == normalized_email).first()
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email address already exists.",
        )

    user = User(
        full_name=payload.full_name,
        email=normalized_email,
        hashed_password=hash_password(payload.password),
        preferred_language=payload.preferred_language,
    )
    db.add(user)
    db.flush()

    preference = UserPreference(
        user_id=user.id,
        interface_language=payload.preferred_language,
        meeting_speech_language=payload.preferred_language,
    )
    db.add(preference)
    audit_service.record_audit(
        db,
        action="auth.register",
        resource_type="user",
        resource_id=user.id,
        user_id=user.id,
        ip_address=request.client.host if request.client else None,
        details={"email": normalized_email, "preferred_language": payload.preferred_language},
    )
    db.commit()

    return _issue_session_token(user, request, db)


@router.post("/login", response_model=AuthResponse)
def login_user(
    payload: LoginRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> AuthResponse:
    """Authenticate an existing user and issue a JWT session."""
    normalized_email = payload.email.strip().lower()
    user = (
        db.query(User)
        .options(joinedload(User.preferences))
        .filter(User.email == normalized_email)
        .first()
    )
    if user is None or not verify_password(payload.password, user.hashed_password):
        audit_service.record_audit(
            db,
            action="auth.login_failed",
            resource_type="user",
            resource_id=user.id if user else None,
            user_id=user.id if user else None,
            status="failure",
            ip_address=request.client.host if request.client else None,
            details={"email": normalized_email},
            commit=True,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
        )

    if not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="This account has been deactivated.",
        )

    audit_service.record_audit(
        db,
        action="auth.login",
        resource_type="user",
        resource_id=user.id,
        user_id=user.id,
        ip_address=request.client.host if request.client else None,
    )
    return _issue_session_token(user, request, db)


@router.post("/logout", response_model=MessageResponse)
def logout_user(
    current_session: UserSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Revoke the current JWT session."""
    current_session.is_revoked = True
    db.add(current_session)
    audit_service.record_audit(
        db,
        action="auth.logout",
        resource_type="session",
        resource_id=current_session.id,
        user_id=current_session.user_id,
    )
    db.commit()
    return MessageResponse(message="Logged out successfully.")


@router.post("/forgot-password", response_model=ForgotPasswordResponse)
def forgot_password(
    payload: ForgotPasswordRequest,
    db: Session = Depends(get_db),
) -> ForgotPasswordResponse:
    """
    Generate and email a cryptographic single-use 6-digit password reset OTP.
    Uses identical cooldown and response semantics whether or not the email exists
    to prevent account enumeration.
    """
    settings = get_settings()
    normalized_email = payload.email.strip().lower()
    cooldown_sec = max(0, int(settings.OTP_RESEND_COOLDOWN_SECONDS))

    if cooldown_sec > 0:
        mono_now = time.monotonic()
        with _OTP_COOLDOWN_LOCK:
            until = _OTP_COOLDOWN_UNTIL.get(normalized_email, 0.0)
            if mono_now < until:
                wait_sec = max(1, int(until - mono_now) + 1)
                raise HTTPException(
                    status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                    detail=f"Please wait {wait_sec} seconds before requesting a new verification code.",
                )
            _OTP_COOLDOWN_UNTIL[normalized_email] = mono_now + cooldown_sec

    user = db.query(User).filter(User.email == normalized_email, User.is_active.is_(True)).first()
    generic_msg = (
        "If an account exists for that email address, a 6-digit verification code has been sent."
    )

    if user is None:
        return ForgotPasswordResponse(
            message=generic_msg,
            expires_in_minutes=settings.RESET_TOKEN_EXPIRE_MINUTES,
            resend_cooldown_seconds=cooldown_sec,
        )

    # Invalidate prior unused OTP records for this user
    now = datetime.now(timezone.utc)
    db.query(PasswordResetToken).filter(
        PasswordResetToken.user_id == user.id,
        PasswordResetToken.used_at.is_(None),
    ).update({"used_at": now})

    otp_code = generate_otp_code(6)
    otp_digest = hash_otp_code(normalized_email, otp_code)
    expires_at = now + timedelta(minutes=settings.RESET_TOKEN_EXPIRE_MINUTES)
    reset_record = PasswordResetToken(
        user_id=user.id,
        token_hash=otp_digest,
        attempts=0,
        max_attempts=max(1, int(settings.OTP_MAX_ATTEMPTS)),
        expires_at=expires_at,
    )
    db.add(reset_record)
    db.commit()

    sent = email_service.send_password_reset_otp_email(
        to_email=user.email,
        full_name=user.full_name,
        otp_code=otp_code,
        expire_minutes=settings.RESET_TOKEN_EXPIRE_MINUTES,
    )
    if not sent:
        logger.warning(
            "Password reset OTP generated for user_id=%s, but SMTP email delivery is unavailable or unconfigured.",
            user.id,
        )

    return ForgotPasswordResponse(
        message=generic_msg,
        expires_in_minutes=settings.RESET_TOKEN_EXPIRE_MINUTES,
        resend_cooldown_seconds=cooldown_sec,
    )


@router.post("/verify-otp", response_model=VerifyOtpResponse)
def verify_reset_otp(
    payload: VerifyOtpRequest,
    db: Session = Depends(get_db),
) -> VerifyOtpResponse:
    """Verify a 6-digit password reset OTP with attempt-limit lockout protection."""
    normalized_email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == normalized_email, User.is_active.is_(True)).first()
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OTP verification code.",
        )

    now = datetime.now(timezone.utc)
    record = (
        db.query(PasswordResetToken)
        .filter(
            PasswordResetToken.user_id == user.id,
            PasswordResetToken.used_at.is_(None),
        )
        .order_by(PasswordResetToken.id.desc())
        .first()
    )
    if record is None or ensure_utc(record.expires_at) <= now:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OTP verification code.",
        )

    if record.attempts >= record.max_attempts:
        record.used_at = now
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Too many failed OTP attempts. Please request a new verification code.",
        )

    expected_digest = hash_otp_code(normalized_email, payload.otp)
    if not hmac.compare_digest(record.token_hash, expected_digest):
        record.attempts += 1
        if record.attempts >= record.max_attempts:
            record.used_at = now
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Too many failed OTP attempts. Please request a new verification code.",
            )
        db.commit()
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired OTP verification code.",
        )

    raw_verify_token, verify_digest = generate_reset_token()
    record.verified_at = now
    record.verify_token_hash = verify_digest
    db.commit()
    return VerifyOtpResponse(
        verified=True,
        verification_token=raw_verify_token,
        message="OTP verified. Set your new password.",
    )


@router.post("/reset-password", response_model=MessageResponse)
def reset_password(
    payload: ResetPasswordRequest,
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Verify single-use reset authorization (verified token or email+OTP), update password hash, and revoke sessions."""
    now = datetime.now(timezone.utc)
    record: PasswordResetToken | None = None

    if payload.verification_token:
        verify_digest = hash_token(payload.verification_token.strip())
        record = (
            db.query(PasswordResetToken)
            .filter(PasswordResetToken.verify_token_hash == verify_digest)
            .first()
        )
        if (
            record is None
            or record.used_at is not None
            or record.verified_at is None
            or ensure_utc(record.expires_at) <= now
        ):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired password reset session. Please verify a new OTP.",
            )
    elif payload.email and payload.otp:
        normalized_email = payload.email.strip().lower()
        user_check = db.query(User).filter(User.email == normalized_email, User.is_active.is_(True)).first()
        if user_check is not None:
            record = (
                db.query(PasswordResetToken)
                .filter(
                    PasswordResetToken.user_id == user_check.id,
                    PasswordResetToken.used_at.is_(None),
                )
                .order_by(PasswordResetToken.id.desc())
                .first()
            )
        if record is None or ensure_utc(record.expires_at) <= now or record.attempts >= record.max_attempts:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired OTP verification code.",
            )
        if not hmac.compare_digest(record.token_hash, hash_otp_code(normalized_email, payload.otp)):
            record.attempts += 1
            if record.attempts >= record.max_attempts:
                record.used_at = now
            db.commit()
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Invalid or expired OTP verification code.",
            )
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Provide a verified reset session token or email with 6-digit OTP.",
        )

    user = db.query(User).filter(User.id == record.user_id).first()
    if user is None or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unable to reset password for this account.",
        )

    user.hashed_password = hash_password(payload.new_password)
    record.used_at = now

    # Revoke all active sessions after password reset
    db.query(UserSession).filter(
        UserSession.user_id == user.id,
        UserSession.is_revoked.is_(False),
    ).update({"is_revoked": True})

    audit_service.record_audit(
        db,
        action="auth.password_reset",
        resource_type="user",
        resource_id=user.id,
        user_id=user.id,
    )
    db.commit()
    return MessageResponse(message="Password has been reset successfully. Please sign in.")


@router.get("/sessions", response_model=list[SessionRead])
def list_sessions(
    current_user: User = Depends(get_current_user),
    current_session: UserSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> list[SessionRead]:
    """List recent login sessions for the authenticated user."""
    sessions = (
        db.query(UserSession)
        .filter(UserSession.user_id == current_user.id)
        .order_by(UserSession.created_at.desc())
        .limit(15)
        .all()
    )
    result: list[SessionRead] = []
    for sess in sessions:
        item = SessionRead.model_validate(sess)
        item.is_current = sess.id == current_session.id
        result.append(item)
    return result


@router.delete("/sessions/{session_id}", response_model=MessageResponse)
def revoke_session(
    session_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Revoke a specific session belonging to the authenticated user."""
    session = (
        db.query(UserSession)
        .filter(UserSession.id == session_id, UserSession.user_id == current_user.id)
        .first()
    )
    if session is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Session not found.",
        )
    session.is_revoked = True
    db.commit()
    return MessageResponse(message="Session revoked.")
