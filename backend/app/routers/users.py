"""Authenticated user profile, avatar upload, preferences, and password management."""

import uuid
from pathlib import Path

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.dependencies import get_current_session, get_current_user
from app.core.security import hash_password, verify_password
from app.database.connection import get_db
from app.models.user import User, UserPreference, UserSession
from app.schemas.auth import (
    ChangePasswordRequest,
    MessageResponse,
    UserPreferenceRead,
    UserPreferenceUpdate,
    UserRead,
    UserUpdate,
)

router = APIRouter(prefix="/api/users", tags=["Users & Settings"])

ALLOWED_IMAGE_SIGNATURES: dict[str, str] = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/gif": ".gif",
}


def _detect_image_extension(data: bytes) -> str | None:
    """Verify image magic bytes and return a safe file extension."""
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if len(data) >= 12 and data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    return None


def _remove_local_avatar(avatar_url: str | None) -> None:
    """Safely remove a previously uploaded local avatar file if present."""
    if not avatar_url or not avatar_url.startswith("/uploads/avatars/"):
        return
    settings = get_settings()
    filename = Path(avatar_url).name
    target = (Path(settings.UPLOAD_DIR) / "avatars" / filename).resolve()
    avatars_root = (Path(settings.UPLOAD_DIR) / "avatars").resolve()
    if target.parent == avatars_root and target.is_file():
        target.unlink(missing_ok=True)


def _get_or_create_preferences(user: User, db: Session) -> UserPreference:
    """Ensure the user has an associated UserPreference record."""
    if user.preferences is not None:
        return user.preferences
    pref = UserPreference(
        user_id=user.id,
        interface_language=user.preferred_language,
        meeting_speech_language=user.preferred_language,
    )
    db.add(pref)
    db.commit()
    db.refresh(pref)
    return pref


@router.get("/me", response_model=UserRead)
def get_my_profile(current_user: User = Depends(get_current_user)) -> UserRead:
    """Return the authenticated user's profile and preferences."""
    return UserRead.model_validate(current_user)


@router.put("/me", response_model=UserRead)
def update_my_profile(
    payload: UserUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserRead:
    """Update the authenticated user's profile details."""
    if payload.email is not None:
        normalized_email = payload.email.strip().lower()
        if normalized_email != current_user.email:
            duplicate = (
                db.query(User)
                .filter(User.email == normalized_email, User.id != current_user.id)
                .first()
            )
            if duplicate is not None:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="Another account is already using this email address.",
                )
            current_user.email = normalized_email

    if payload.full_name is not None:
        current_user.full_name = payload.full_name
    if "job_title" in payload.model_fields_set:
        current_user.job_title = payload.job_title
    if "bio" in payload.model_fields_set:
        current_user.bio = payload.bio

    if payload.preferred_language is not None:
        current_user.preferred_language = payload.preferred_language
        pref = _get_or_create_preferences(current_user, db)
        pref.interface_language = payload.preferred_language

    db.add(current_user)
    db.commit()

    refreshed = (
        db.query(User)
        .options(joinedload(User.preferences))
        .filter(User.id == current_user.id)
        .first()
    )
    return UserRead.model_validate(refreshed)


@router.post("/me/avatar", response_model=UserRead)
async def upload_my_avatar(
    file: UploadFile = File(...),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserRead:
    """Upload and validate a profile picture (PNG, JPEG, WEBP, GIF up to 2 MB)."""
    settings = get_settings()
    if file.content_type not in ALLOWED_IMAGE_SIGNATURES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported image format. Upload PNG, JPG, WEBP, or GIF.",
        )

    raw_bytes = await file.read(settings.MAX_AVATAR_SIZE_BYTES + 1)
    if len(raw_bytes) == 0:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Uploaded file is empty.",
        )
    if len(raw_bytes) > settings.MAX_AVATAR_SIZE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Profile picture must be 2 MB or smaller.",
        )

    ext = _detect_image_extension(raw_bytes)
    if ext is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid image file content.",
        )

    avatars_dir = Path(settings.UPLOAD_DIR) / "avatars"
    avatars_dir.mkdir(parents=True, exist_ok=True)

    filename = f"user_{current_user.id}_{uuid.uuid4().hex[:12]}{ext}"
    destination = avatars_dir / filename
    destination.write_bytes(raw_bytes)

    _remove_local_avatar(current_user.avatar_url)
    current_user.avatar_url = f"/uploads/avatars/{filename}"
    db.add(current_user)
    db.commit()

    refreshed = (
        db.query(User)
        .options(joinedload(User.preferences))
        .filter(User.id == current_user.id)
        .first()
    )
    return UserRead.model_validate(refreshed)


@router.delete("/me/avatar", response_model=UserRead)
def delete_my_avatar(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserRead:
    """Remove the authenticated user's profile picture."""
    _remove_local_avatar(current_user.avatar_url)
    current_user.avatar_url = None
    db.add(current_user)
    db.commit()

    refreshed = (
        db.query(User)
        .options(joinedload(User.preferences))
        .filter(User.id == current_user.id)
        .first()
    )
    return UserRead.model_validate(refreshed)


@router.put("/me/preferences", response_model=UserPreferenceRead)
def update_my_preferences(
    payload: UserPreferenceUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> UserPreferenceRead:
    """Update language, AI summary, and notification preferences."""
    pref = _get_or_create_preferences(current_user, db)

    if payload.interface_language is not None:
        pref.interface_language = payload.interface_language
        current_user.preferred_language = payload.interface_language
        db.add(current_user)
    if payload.meeting_speech_language is not None:
        pref.meeting_speech_language = payload.meeting_speech_language
    if payload.summary_output_language is not None:
        pref.summary_output_language = payload.summary_output_language
    if payload.translation_source_language is not None:
        pref.translation_source_language = payload.translation_source_language
    if payload.translation_target_language is not None:
        pref.translation_target_language = payload.translation_target_language
    if payload.auto_detect_language is not None:
        pref.auto_detect_language = payload.auto_detect_language
    if payload.summary_format is not None:
        pref.summary_format = payload.summary_format
    if payload.email_notifications is not None:
        pref.email_notifications = payload.email_notifications
    if payload.reminder_notifications is not None:
        pref.reminder_notifications = payload.reminder_notifications
    if payload.reminder_lead_hours is not None:
        pref.reminder_lead_hours = payload.reminder_lead_hours
    if payload.issue_sensitivity is not None:
        pref.issue_sensitivity = payload.issue_sensitivity
    if "custom_flagged_terms" in payload.model_fields_set:
        pref.custom_flagged_terms = (payload.custom_flagged_terms or "").strip() or None
    if payload.timezone is not None:
        pref.timezone = payload.timezone

    db.add(pref)
    db.commit()
    db.refresh(pref)
    return UserPreferenceRead.model_validate(pref)


@router.post("/me/change-password", response_model=MessageResponse)
def change_my_password(
    payload: ChangePasswordRequest,
    current_user: User = Depends(get_current_user),
    current_session: UserSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> MessageResponse:
    """Verify current password, update to new password, and revoke other sessions."""
    if not verify_password(payload.current_password, current_user.hashed_password):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Current password is incorrect.",
        )

    if payload.current_password == payload.new_password:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="New password must be different from your current password.",
        )

    current_user.hashed_password = hash_password(payload.new_password)
    db.add(current_user)

    # Revoke all other sessions while keeping the current session active
    db.query(UserSession).filter(
        UserSession.user_id == current_user.id,
        UserSession.id != current_session.id,
        UserSession.is_revoked.is_(False),
    ).update({"is_revoked": True})

    db.commit()
    return MessageResponse(message="Password updated successfully.")
