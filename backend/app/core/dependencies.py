"""FastAPI dependencies for JWT authentication and active session validation."""

from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from sqlalchemy.orm import Session, joinedload

from app.core.security import decode_access_token
from app.database.connection import get_db
from app.models.user import User, UserSession

bearer_scheme = HTTPBearer(auto_error=False)


def ensure_utc(dt: datetime) -> datetime:
    """Normalize naive SQLite datetimes to timezone-aware UTC datetimes."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def get_current_session_and_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> tuple[UserSession, User]:
    """Authenticate Bearer JWT and verify an active, non-revoked session in SQLite."""
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Authentication required or session expired.",
        headers={"WWW-Authenticate": "Bearer"},
    )
    if credentials is None or credentials.scheme.lower() != "bearer":
        raise unauthorized

    try:
        payload = decode_access_token(credentials.credentials)
        user_id = int(payload["sub"])
        jti = str(payload["jti"])
    except (InvalidTokenError, ValueError, KeyError):
        raise unauthorized

    session = (
        db.query(UserSession)
        .filter(UserSession.jti == jti, UserSession.user_id == user_id)
        .first()
    )
    if session is None or session.is_revoked:
        raise unauthorized

    if ensure_utc(session.expires_at) <= datetime.now(timezone.utc):
        raise unauthorized

    user = (
        db.query(User)
        .options(joinedload(User.preferences))
        .filter(User.id == user_id)
        .first()
    )
    if user is None or not user.is_active:
        raise unauthorized

    return session, user


def get_current_user(
    auth_ctx: tuple[UserSession, User] = Depends(get_current_session_and_user),
) -> User:
    """Return the authenticated active User."""
    return auth_ctx[1]


def get_current_session(
    auth_ctx: tuple[UserSession, User] = Depends(get_current_session_and_user),
) -> UserSession:
    """Return the active UserSession associated with the request JWT."""
    return auth_ctx[0]


def resolve_user_from_header_or_query(
    request: Request,
    token: str | None,
    db: Session,
) -> User:
    """Authenticate media stream/download requests via Authorization header or ?token=."""
    auth_header = request.headers.get("authorization") or ""
    raw_token = None
    if auth_header.lower().startswith("bearer "):
        raw_token = auth_header[7:].strip()
    elif token:
        raw_token = token.strip()

    unauthorized = HTTPException(status_code=401, detail="Authentication required.")
    if not raw_token:
        raise unauthorized

    try:
        payload = decode_access_token(raw_token)
        user_id = int(payload["sub"])
        jti = str(payload["jti"])
    except (InvalidTokenError, ValueError, KeyError):
        raise unauthorized

    session = (
        db.query(UserSession)
        .filter(UserSession.jti == jti, UserSession.user_id == user_id)
        .first()
    )
    if session is None or session.is_revoked or ensure_utc(session.expires_at) <= datetime.now(timezone.utc):
        raise unauthorized

    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    if user is None:
        raise unauthorized
    return user
