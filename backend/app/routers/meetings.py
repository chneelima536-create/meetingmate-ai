"""REST endpoints for Meeting Management, Invitations, Waiting Room, and Host Controls."""

import secrets
import string
import uuid
from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.config import get_settings
from app.core.dependencies import ensure_utc, get_current_user
from app.database.connection import get_db
from app.models.meeting import (
    Meeting,
    MeetingChatMessage,
    MeetingInvitation,
    MeetingParticipant,
)
from app.models.user import User
from app.schemas.meeting import (
    ChatMessageRead,
    HostParticipantAction,
    InvitationRead,
    MeetingCreate,
    MeetingDetailRead,
    MeetingInviteCreate,
    MeetingJoinRequest,
    MeetingJoinResponse,
    MeetingLanguageUpdate,
    MeetingLockUpdate,
    MeetingRead,
    ParticipantRead,
    WaitingRoomToggleUpdate,
    validate_meeting_code_format,
)
from pydantic import BaseModel
from app.services import analytics_service, audit_service
from app.websocket.signaling import room_manager

router = APIRouter(prefix="/api/meetings", tags=["Meetings"])

CODE_ALPHABET = string.ascii_lowercase + string.digits


def _generate_unique_meeting_code(db: Session) -> str:
    """Generate a unique mm-xxxx-xxxx meeting code."""
    for _ in range(10):
        part1 = "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
        part2 = "".join(secrets.choice(CODE_ALPHABET) for _ in range(4))
        code = f"mm-{part1}-{part2}"
        if db.query(Meeting.id).filter(Meeting.meeting_code == code).first() is None:
            return code
    raise HTTPException(status_code=500, detail="Unable to allocate unique meeting code.")


def _build_invite_link(meeting_code: str, invite_token: str) -> str:
    settings = get_settings()
    base = settings.FRONTEND_URL.rstrip("/")
    return f"{base}/meetings/join/{meeting_code}?invite={invite_token}"


def _serialize_meeting(
    meeting: Meeting,
    current_user_id: int,
    db: Session,
) -> MeetingRead:
    admitted_count = (
        db.query(MeetingParticipant)
        .filter(
            MeetingParticipant.meeting_id == meeting.id,
            MeetingParticipant.status == "admitted",
        )
        .count()
    )
    my_part = (
        db.query(MeetingParticipant)
        .filter(
            MeetingParticipant.meeting_id == meeting.id,
            MeetingParticipant.user_id == current_user_id,
        )
        .first()
    )
    primary_invite = (
        db.query(MeetingInvitation)
        .filter(
            MeetingInvitation.meeting_id == meeting.id,
            MeetingInvitation.is_active.is_(True),
        )
        .order_by(MeetingInvitation.created_at.asc())
        .first()
    )
    invite_link = (
        _build_invite_link(meeting.meeting_code, primary_invite.invite_token)
        if primary_invite and meeting.host_id == current_user_id
        else None
    )

    return MeetingRead(
        id=meeting.id,
        meeting_code=meeting.meeting_code,
        room_uuid=meeting.room_uuid,
        title=meeting.title,
        description=meeting.description,
        host_id=meeting.host_id,
        host_name=meeting.host.full_name if meeting.host else "Host",
        status=meeting.status,
        is_locked=meeting.is_locked,
        waiting_room_enabled=meeting.waiting_room_enabled,
        language=meeting.language,
        scheduled_at=meeting.scheduled_at,
        started_at=meeting.started_at,
        ended_at=meeting.ended_at,
        created_at=meeting.created_at,
        participant_count=admitted_count,
        my_role=my_part.role if my_part else None,
        my_status=my_part.status if my_part else None,
        invite_link=invite_link,
    )


def _get_meeting_or_404(meeting_code: str, db: Session) -> Meeting:
    try:
        normalized = validate_meeting_code_format(meeting_code)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    meeting = (
        db.query(Meeting)
        .options(joinedload(Meeting.host))
        .filter(Meeting.meeting_code == normalized)
        .first()
    )
    if meeting is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found.")
    return meeting


def _require_host(meeting: Meeting, user: User) -> None:
    if meeting.host_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only the meeting host can perform this action.",
        )


def _require_admitted_or_host(meeting: Meeting, user: User, db: Session) -> MeetingParticipant:
    if meeting.host_id == user.id:
        part = (
            db.query(MeetingParticipant)
            .filter(
                MeetingParticipant.meeting_id == meeting.id,
                MeetingParticipant.user_id == user.id,
            )
            .first()
        )
        if part is not None:
            return part
    part = (
        db.query(MeetingParticipant)
        .filter(
            MeetingParticipant.meeting_id == meeting.id,
            MeetingParticipant.user_id == user.id,
            MeetingParticipant.status == "admitted",
        )
        .first()
    )
    if part is None:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You must be admitted to this meeting to access its details.",
        )
    return part


@router.get("", response_model=list[MeetingRead])
def list_meetings(
    status_filter: str | None = Query(default=None, alias="status"),
    search: str | None = Query(default=None, max_length=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[MeetingRead]:
    """List meetings hosted by or participated in by the authenticated user."""
    query = (
        db.query(Meeting)
        .options(joinedload(Meeting.host))
        .outerjoin(
            MeetingParticipant,
            (MeetingParticipant.meeting_id == Meeting.id)
            & (MeetingParticipant.user_id == current_user.id),
        )
        .filter(
            or_(
                Meeting.host_id == current_user.id,
                MeetingParticipant.user_id == current_user.id,
            )
        )
    )

    if status_filter in ("scheduled", "active", "completed"):
        query = query.filter(Meeting.status == status_filter)

    if search and search.strip():
        term = f"%{search.strip()}%"
        query = query.filter(
            or_(Meeting.title.ilike(term), Meeting.meeting_code.ilike(term))
        )

    meetings = query.distinct().order_by(Meeting.created_at.desc()).limit(100).all()
    return [_serialize_meeting(m, current_user.id, db) for m in meetings]


@router.post("", response_model=MeetingDetailRead, status_code=status.HTTP_201_CREATED)
def create_meeting(
    payload: MeetingCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingDetailRead:
    """Create a new meeting room with unique meeting code, host participant, and invite link."""
    now = datetime.now(timezone.utc)
    meeting_code = _generate_unique_meeting_code(db)
    room_uuid = uuid.uuid4().hex

    initial_status = "active" if payload.start_immediately else "scheduled"
    meeting = Meeting(
        meeting_code=meeting_code,
        room_uuid=room_uuid,
        title=payload.title,
        description=payload.description,
        host_id=current_user.id,
        status=initial_status,
        scheduled_at=payload.scheduled_at,
        started_at=now if payload.start_immediately else None,
        waiting_room_enabled=payload.waiting_room_enabled,
        language=payload.language or current_user.preferred_language,
    )
    db.add(meeting)
    db.flush()

    host_participant = MeetingParticipant(
        meeting_id=meeting.id,
        user_id=current_user.id,
        role="host",
        status="admitted",
        joined_at=now if payload.start_immediately else None,
    )
    db.add(host_participant)

    invite_token = secrets.token_urlsafe(24)
    invitation = MeetingInvitation(
        meeting_id=meeting.id,
        invited_by_id=current_user.id,
        invite_token=invite_token,
        expires_at=now + timedelta(days=7),
    )
    db.add(invitation)
    audit_service.record_audit(
        db,
        action="meeting.create",
        resource_type="meeting",
        resource_id=meeting_code,
        user_id=current_user.id,
        details={"title": payload.title, "status": initial_status},
    )
    db.commit()

    refreshed = _get_meeting_or_404(meeting_code, db)
    base = _serialize_meeting(refreshed, current_user.id, db)
    return MeetingDetailRead(
        **base.model_dump(),
        participants=[
            ParticipantRead(
                user_id=current_user.id,
                full_name=current_user.full_name,
                email=current_user.email,
                avatar_url=current_user.avatar_url,
                role="host",
                status="admitted",
                is_muted_by_host=False,
                joined_at=host_participant.joined_at,
            )
        ],
        invitations=[
            InvitationRead(
                id=invitation.id,
                invite_token=invitation.invite_token,
                invitee_email=invitation.invitee_email,
                invite_link=_build_invite_link(meeting_code, invitation.invite_token),
                is_active=invitation.is_active,
                expires_at=invitation.expires_at,
                created_at=invitation.created_at,
            )
        ],
    )


@router.get("/{meeting_code}", response_model=MeetingDetailRead)
def get_meeting_detail(
    meeting_code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingDetailRead:
    """Get meeting metadata; full participant & invite lists require admitted/host access."""
    meeting = _get_meeting_or_404(meeting_code, db)
    base = _serialize_meeting(meeting, current_user.id, db)

    is_authorized_member = meeting.host_id == current_user.id or base.my_status == "admitted"
    if not is_authorized_member:
        return MeetingDetailRead(**base.model_dump(), participants=[], invitations=[])

    rows = (
        db.query(MeetingParticipant, User)
        .join(User, MeetingParticipant.user_id == User.id)
        .filter(MeetingParticipant.meeting_id == meeting.id)
        .order_by(MeetingParticipant.created_at.asc())
        .all()
    )
    participants = [
        ParticipantRead(
            user_id=u.id,
            full_name=u.full_name,
            email=u.email if meeting.host_id == current_user.id else None,
            avatar_url=u.avatar_url,
            role=p.role,
            status=p.status,
            is_muted_by_host=p.is_muted_by_host,
            joined_at=p.joined_at,
        )
        for p, u in rows
    ]

    invitations: list[InvitationRead] = []
    if meeting.host_id == current_user.id:
        inv_rows = (
            db.query(MeetingInvitation)
            .filter(MeetingInvitation.meeting_id == meeting.id, MeetingInvitation.is_active.is_(True))
            .order_by(MeetingInvitation.created_at.desc())
            .all()
        )
        invitations = [
            InvitationRead(
                id=inv.id,
                invite_token=inv.invite_token,
                invitee_email=inv.invitee_email,
                invite_link=_build_invite_link(meeting.meeting_code, inv.invite_token),
                is_active=inv.is_active,
                expires_at=inv.expires_at,
                created_at=inv.created_at,
            )
            for inv in inv_rows
        ]

    return MeetingDetailRead(**base.model_dump(), participants=participants, invitations=invitations)


@router.post("/{meeting_code}/join", response_model=MeetingJoinResponse)
async def join_meeting(
    meeting_code: str,
    payload: MeetingJoinRequest | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingJoinResponse:
    """Request to join a meeting (enters waiting room or admits directly based on rules)."""
    meeting = _get_meeting_or_404(meeting_code, db)
    now = datetime.now(timezone.utc)

    if meeting.status == "completed":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="This meeting has already ended.",
        )

    invite_valid = False
    if payload and payload.invite_token:
        invite = (
            db.query(MeetingInvitation)
            .filter(
                MeetingInvitation.meeting_id == meeting.id,
                MeetingInvitation.invite_token == payload.invite_token.strip(),
                MeetingInvitation.is_active.is_(True),
            )
            .first()
        )
        if invite is None or (invite.expires_at and ensure_utc(invite.expires_at) <= now):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This invitation link is invalid or expired.",
            )
        invite_valid = True

    participant = (
        db.query(MeetingParticipant)
        .filter(
            MeetingParticipant.meeting_id == meeting.id,
            MeetingParticipant.user_id == current_user.id,
        )
        .first()
    )

    if participant and participant.status in ("removed", "rejected") and meeting.host_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You are not permitted to join this meeting.",
        )

    if meeting.is_locked and meeting.host_id != current_user.id:
        already_admitted = participant is not None and participant.status == "admitted"
        if not already_admitted:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This meeting is currently locked by the host.",
            )

    settings = get_settings()

    if meeting.host_id == current_user.id:
        if meeting.status == "scheduled":
            meeting.status = "active"
            meeting.started_at = now
        if participant is None:
            participant = MeetingParticipant(
                meeting_id=meeting.id,
                user_id=current_user.id,
                role="host",
                status="admitted",
                joined_at=now,
            )
            db.add(participant)
        else:
            participant.role = "host"
            participant.status = "admitted"
            participant.joined_at = participant.joined_at or now
        db.commit()
        return MeetingJoinResponse(
            meeting=_serialize_meeting(meeting, current_user.id, db),
            participant_status="admitted",
            participant_role="host",
            ice_servers=settings.ice_servers,
            message="Joined as meeting host.",
        )

    # Non-host participant
    should_admit_directly = (
        (participant is not None and participant.status == "admitted")
        or (not meeting.waiting_room_enabled)
        or (invite_valid and not meeting.waiting_room_enabled)
    )
    target_status = "admitted" if should_admit_directly else "waiting"

    if participant is None:
        participant = MeetingParticipant(
            meeting_id=meeting.id,
            user_id=current_user.id,
            role="participant",
            status=target_status,
            joined_at=now if target_status == "admitted" else None,
        )
        db.add(participant)
    else:
        if participant.status != "admitted":
            participant.status = target_status
        if target_status == "admitted" and participant.joined_at is None:
            participant.joined_at = now

    db.commit()
    db.refresh(participant)

    return MeetingJoinResponse(
        meeting=_serialize_meeting(meeting, current_user.id, db),
        participant_status=participant.status,
        participant_role=participant.role,
        ice_servers=settings.ice_servers if participant.status == "admitted" else [],
        message=(
            "Admitted to meeting."
            if participant.status == "admitted"
            else "Waiting for host approval to enter the meeting."
        ),
    )


@router.post("/{meeting_code}/start", response_model=MeetingRead)
def start_meeting(
    meeting_code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingRead:
    """Host starts a scheduled meeting."""
    meeting = _get_meeting_or_404(meeting_code, db)
    _require_host(meeting, current_user)
    if meeting.status == "completed":
        raise HTTPException(status_code=400, detail="Completed meetings cannot be restarted.")

    if meeting.status == "scheduled":
        meeting.status = "active"
        meeting.started_at = datetime.now(timezone.utc)
        db.commit()

    return _serialize_meeting(meeting, current_user.id, db)


@router.post("/{meeting_code}/end", response_model=MeetingRead)
async def end_meeting(
    meeting_code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingRead:
    """Host ends the meeting for all participants."""
    meeting = _get_meeting_or_404(meeting_code, db)
    _require_host(meeting, current_user)

    now = datetime.now(timezone.utc)
    meeting.status = "completed"
    meeting.ended_at = now
    db.query(MeetingParticipant).filter(
        MeetingParticipant.meeting_id == meeting.id,
        MeetingParticipant.status == "waiting",
    ).update({"status": "rejected"})
    audit_service.record_audit(
        db,
        action="meeting.end",
        resource_type="meeting",
        resource_id=meeting.meeting_code,
        user_id=current_user.id,
    )
    db.commit()

    await room_manager.end_room(meeting.meeting_code)
    return _serialize_meeting(meeting, current_user.id, db)


@router.post("/{meeting_code}/leave")
def leave_meeting(
    meeting_code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Record participant leave timestamp."""
    meeting = _get_meeting_or_404(meeting_code, db)
    participant = (
        db.query(MeetingParticipant)
        .filter(
            MeetingParticipant.meeting_id == meeting.id,
            MeetingParticipant.user_id == current_user.id,
        )
        .first()
    )
    if participant and participant.role != "host":
        participant.left_at = datetime.now(timezone.utc)
        db.commit()
    return {"message": "Left meeting."}


@router.post("/{meeting_code}/lock", response_model=MeetingRead)
async def toggle_meeting_lock(
    meeting_code: str,
    payload: MeetingLockUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingRead:
    """Host locks or unlocks the meeting room."""
    meeting = _get_meeting_or_404(meeting_code, db)
    _require_host(meeting, current_user)
    meeting.is_locked = payload.is_locked
    db.commit()
    await room_manager.notify_lock_changed(meeting.meeting_code, meeting.is_locked)
    return _serialize_meeting(meeting, current_user.id, db)


@router.post("/{meeting_code}/waiting-room", response_model=MeetingRead)
def toggle_waiting_room(
    meeting_code: str,
    payload: WaitingRoomToggleUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingRead:
    """Host enables or disables the waiting room."""
    meeting = _get_meeting_or_404(meeting_code, db)
    _require_host(meeting, current_user)
    meeting.waiting_room_enabled = payload.waiting_room_enabled
    db.commit()
    return _serialize_meeting(meeting, current_user.id, db)


@router.post("/{meeting_code}/participants/action")
async def host_participant_action(
    meeting_code: str,
    payload: HostParticipantAction,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str]:
    """Host admits, rejects, mutes, or removes a participant."""
    meeting = _get_meeting_or_404(meeting_code, db)
    _require_host(meeting, current_user)

    if payload.user_id == current_user.id:
        raise HTTPException(status_code=400, detail="Host cannot target themselves with this action.")

    participant = (
        db.query(MeetingParticipant)
        .filter(
            MeetingParticipant.meeting_id == meeting.id,
            MeetingParticipant.user_id == payload.user_id,
        )
        .first()
    )
    if participant is None:
        raise HTTPException(status_code=404, detail="Participant not found in this meeting.")

    now = datetime.now(timezone.utc)
    if payload.action == "admit":
        participant.status = "admitted"
        participant.joined_at = participant.joined_at or now
        db.commit()
        await room_manager.promote_waiting_user(meeting.meeting_code, payload.user_id, db, meeting)
        return {"message": "Participant admitted."}

    if payload.action == "reject":
        participant.status = "rejected"
        db.commit()
        await room_manager.reject_or_remove_user(
            meeting.meeting_code,
            payload.user_id,
            "rejected",
            "Your request to join this meeting was declined by the host.",
        )
        return {"message": "Participant rejected."}

    if payload.action == "mute":
        participant.is_muted_by_host = True
        db.commit()
        await room_manager.force_mute_user(meeting.meeting_code, payload.user_id)
        return {"message": "Participant muted."}

    # action == "remove"
    participant.status = "removed"
    participant.left_at = now
    db.commit()
    await room_manager.reject_or_remove_user(
        meeting.meeting_code,
        payload.user_id,
        "removed",
        "You have been removed from the meeting by the host.",
    )
    return {"message": "Participant removed."}


@router.post("/{meeting_code}/invitations", response_model=InvitationRead, status_code=201)
def create_invitation(
    meeting_code: str,
    payload: MeetingInviteCreate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> InvitationRead:
    """Host generates an additional shareable invitation link."""
    meeting = _get_meeting_or_404(meeting_code, db)
    _require_host(meeting, current_user)

    now = datetime.now(timezone.utc)
    inv = MeetingInvitation(
        meeting_id=meeting.id,
        invited_by_id=current_user.id,
        invite_token=secrets.token_urlsafe(24),
        invitee_email=payload.invitee_email,
        expires_at=now + timedelta(hours=payload.expires_hours),
    )
    db.add(inv)
    db.commit()
    db.refresh(inv)

    return InvitationRead(
        id=inv.id,
        invite_token=inv.invite_token,
        invitee_email=inv.invitee_email,
        invite_link=_build_invite_link(meeting.meeting_code, inv.invite_token),
        is_active=inv.is_active,
        expires_at=inv.expires_at,
        created_at=inv.created_at,
    )


@router.get("/{meeting_code}/messages", response_model=list[ChatMessageRead])
def get_meeting_chat_history(
    meeting_code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[ChatMessageRead]:
    """Return persisted chat messages for admitted participants."""
    meeting = _get_meeting_or_404(meeting_code, db)
    _require_admitted_or_host(meeting, current_user, db)

    messages = (
        db.query(MeetingChatMessage)
        .filter(MeetingChatMessage.meeting_id == meeting.id)
        .order_by(MeetingChatMessage.created_at.asc())
        .limit(200)
        .all()
    )
    return [ChatMessageRead.model_validate(m) for m in messages]


@router.get("/{meeting_code}/ice-config")
def get_meeting_ice_config(
    meeting_code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, list[dict]]:
    """Return WebRTC STUN/TURN ICE server config for admitted participants."""
    meeting = _get_meeting_or_404(meeting_code, db)
    _require_admitted_or_host(meeting, current_user, db)
    settings = get_settings()
    return {"ice_servers": settings.ice_servers}


class ConnectionQualityReport(BaseModel):
    """WebRTC peer connection quality telemetry sample."""

    peer_user_id: int | None = None
    connection_state: str
    rtt_ms: float | None = None
    packet_loss_percent: float | None = None


@router.get("/{meeting_code}/analytics", response_model=analytics_service.MeetingAnalyticsResponse)
def get_meeting_analytics(
    meeting_code: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> analytics_service.MeetingAnalyticsResponse:
    """Return duration, attendance, speaking time, and quality/moderation analytics for a meeting."""
    meeting = _get_meeting_or_404(meeting_code, db)
    _require_admitted_or_host(meeting, current_user, db)
    return analytics_service.compute_meeting_analytics(meeting, db)


@router.post("/{meeting_code}/connection-quality")
def report_connection_quality(
    meeting_code: str,
    payload: ConnectionQualityReport,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, str | bool]:
    """Record degraded WebRTC connection quality (failed/disconnected, high RTT, or packet loss)."""
    from app.models.issue import MeetingIssue

    meeting = _get_meeting_or_404(meeting_code, db)
    _require_admitted_or_host(meeting, current_user, db)

    degraded = (
        payload.connection_state in {"failed", "disconnected"}
        or (payload.rtt_ms is not None and payload.rtt_ms >= 500)
        or (payload.packet_loss_percent is not None and payload.packet_loss_percent >= 5.0)
    )
    if not degraded:
        return {"recorded": False, "status": "healthy"}

    details = []
    if payload.connection_state in {"failed", "disconnected"}:
        details.append(f"state={payload.connection_state}")
    if payload.rtt_ms is not None:
        details.append(f"RTT={round(payload.rtt_ms)}ms")
    if payload.packet_loss_percent is not None:
        details.append(f"packet_loss={round(payload.packet_loss_percent, 1)}%")

    issue = MeetingIssue(
        meeting_id=meeting.id,
        created_by_id=current_user.id,
        category="low_audio_quality",
        severity="high" if payload.connection_state == "failed" else "medium",
        title="WebRTC connection quality degradation detected",
        explanation=(
            f"Participant {current_user.full_name} experienced degraded WebRTC media quality "
            f"({', '.join(details)})."
        ),
        evidence_quote=", ".join(details),
        speaker_label=current_user.full_name,
        timestamp="live",
        sensitivity="medium",
        detection_source="technical",
        status="open",
    )
    db.add(issue)
    db.commit()
    return {"recorded": True, "status": "degraded"}


@router.patch("/{meeting_code}/language", response_model=MeetingRead)
def update_meeting_language(
    meeting_code: str,
    payload: MeetingLanguageUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MeetingRead:
    """Host overrides the speech/AI language for an individual meeting."""
    meeting = _get_meeting_or_404(meeting_code, db)
    _require_host(meeting, current_user)
    meeting.language = payload.language
    db.commit()
    db.refresh(meeting)
    return _serialize_meeting(meeting, current_user.id, db)
