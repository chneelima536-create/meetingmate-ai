"""Password hashing, JWT token handling, and reset token utilities."""

import hashlib
import secrets
from datetime import datetime, timedelta, timezone

import bcrypt
import jwt
from jwt import InvalidTokenError

from app.core.config import get_settings


def hash_password(password: str) -> str:
    """Hash a plain-text password using bcrypt."""
    password_bytes = password.encode("utf-8")
    salt = bcrypt.gensalt(rounds=12)
    return bcrypt.hashpw(password_bytes, salt).decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verify a plain-text password against a stored bcrypt hash."""
    try:
        return bcrypt.checkpw(
            plain_password.encode("utf-8"),
            hashed_password.encode("utf-8"),
        )
    except ValueError:
        return False


def create_access_token(
    user_id: int,
    jti: str,
    expires_minutes: int | None = None,
) -> tuple[str, datetime]:
    """Create a signed JWT access token and return (token, expires_at)."""
    settings = get_settings()
    now = datetime.now(timezone.utc)
    minutes = expires_minutes if expires_minutes is not None else settings.ACCESS_TOKEN_EXPIRE_MINUTES
    expires_at = now + timedelta(minutes=minutes)

    payload = {
        "sub": str(user_id),
        "jti": jti,
        "iat": now,
        "exp": expires_at,
        "type": "access",
    }
    token = jwt.encode(payload, settings.SECRET_KEY, algorithm=settings.JWT_ALGORITHM)
    return token, expires_at


def decode_access_token(token: str) -> dict:
    """Decode and validate a JWT access token. Raises InvalidTokenError on failure."""
    settings = get_settings()
    payload = jwt.decode(
        token,
        settings.SECRET_KEY,
        algorithms=[settings.JWT_ALGORITHM],
    )
    if payload.get("type") != "access" or not payload.get("sub") or not payload.get("jti"):
        raise InvalidTokenError("Invalid token payload.")
    return payload


def generate_reset_token() -> tuple[str, str]:
    """Generate a URL-safe password reset token and its SHA-256 hash."""
    raw_token = secrets.token_urlsafe(32)
    return raw_token, hash_token(raw_token)


def generate_otp_code(length: int = 6) -> str:
    """Generate a cryptographically random numeric OTP code of fixed length."""
    upper = 10 ** length
    return f"{secrets.randbelow(upper):0{length}d}"


def hash_otp_code(email: str, otp: str) -> str:
    """Compute a domain-separated SHA-256 digest of an email + OTP pair."""
    normalized = f"otp:{email.strip().lower()}:{otp.strip()}"
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def hash_token(raw_token: str) -> str:
    """Return SHA-256 hex digest of a token for safe database storage."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()
