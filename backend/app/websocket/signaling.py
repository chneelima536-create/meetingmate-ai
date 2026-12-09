"""FastAPI WebSocket signaling manager for WebRTC, waiting room, chat, and host controls."""

import logging
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone

from fastapi import APIRouter, WebSocket, WebSocketDisconnect
from jwt import InvalidTokenError
from sqlalchemy.orm import Session

from app.core.dependencies import ensure_utc
from app.core.security import decode_access_token
from app.database.connection import get_db
from app.models.meeting import Meeting, MeetingChatMessage, MeetingParticipant
from app.models.recording import Recording, RecordingConsent
from app.models.user import User, UserSession
from app.schemas.meeting import validate_meeting_code_format

logger = logging.getLogger("meetmind.ws")

router = APIRouter(tags=["Meeting WebSocket"])


@dataclass
class ConnectedClient:
    """In-memory handle for an authenticated WebSocket client inside a room."""

    websocket: WebSocket
    user_id: int
    full_name: str
    avatar_url: str | None
    role: str
    mic_enabled: bool = True
    camera_enabled: bool = True
    screen_sharing: bool = False

    def to_peer_dict(self) -> dict:
        return {
            "user_id": self.user_id,
            "full_name": self.full_name,
            "avatar_url": self.avatar_url,
            "role": self.role,
            "mic_enabled": self.mic_enabled,
            "camera_enabled": self.camera_enabled,
            "screen_sharing": self.screen_sharing,
        }


class RoomConnectionManager:
    """Manages admitted and waiting-room WebSocket connections per meeting_code."""

    def __init__(self) -> None:
        self.admitted: dict[str, dict[int, ConnectedClient]] = {}
        self.waiting: dict[str, dict[int, ConnectedClient]] = {}

    def get_admitted_peers(self, meeting_code: str) -> list[dict]:
        room = self.admitted.get(meeting_code, {})
        return [client.to_peer_dict() for client in room.values()]

    def get_waiting_peers(self, meeting_code: str) -> list[dict]:
        room = self.waiting.get(meeting_code, {})
        return [
            {
                "user_id": client.user_id,
                "full_name": client.full_name,
                "avatar_url": client.avatar_url,
            }
            for client in room.values()
        ]

    async def safe_send(self, websocket: WebSocket, payload: dict) -> bool:
        try:
            await websocket.send_json(payload)
            return True
        except Exception:
            return False

    async def send_to_admitted_user(self, meeting_code: str, user_id: int, payload: dict) -> bool:
        client = self.admitted.get(meeting_code, {}).get(user_id)
        if client is None:
            return False
        return await self.safe_send(client.websocket, payload)

    async def broadcast_admitted(
        self, meeting_code: str, payload: dict, exclude_user_id: int | None = None
    ) -> None:
        room = list(self.admitted.get(meeting_code, {}).values())
        for client in room:
            if exclude_user_id is not None and client.user_id == exclude_user_id:
                continue
            await self.safe_send(client.websocket, payload)

    async def add_admitted(self, meeting_code: str, client: ConnectedClient, db: Session, meeting: Meeting) -> None:
        # Close any stale socket for the same user in this room
        existing = self.admitted.get(meeting_code, {}).get(client.user_id)
        if existing is not None:
            try:
                await existing.websocket.close(code=4000, reason="Replaced by new connection")
            except Exception:
                pass

        self.admitted.setdefault(meeting_code, {})[client.user_id] = client

        # Load recent chat history for this meeting
        messages = (
            db.query(MeetingChatMessage)
            .filter(MeetingChatMessage.meeting_id == meeting.id)
            .order_by(MeetingChatMessage.created_at.asc())
            .limit(100)
            .all()
        )
        chat_history = [
            {
                "id": m.id,
                "meeting_id": m.meeting_id,
                "sender_id": m.sender_id,
                "sender_name": m.sender_name,
                "content": m.content,
                "created_at": ensure_utc(m.created_at).isoformat(),
            }
            for m in messages
        ]

        # Build waiting list from DB for host
        waiting_list = []
        if client.role == "host":
            waiting_rows = (
                db.query(MeetingParticipant, User)
                .join(User, MeetingParticipant.user_id == User.id)
                .filter(
                    MeetingParticipant.meeting_id == meeting.id,
                    MeetingParticipant.status == "waiting",
                )
                .all()
            )
            waiting_list = [
                {
                    "user_id": u.id,
                    "full_name": u.full_name,
                    "avatar_url": u.avatar_url,
                }
                for _, u in waiting_rows
            ]

        active_rec = (
            db.query(Recording)
            .filter(
                Recording.meeting_id == meeting.id,
                Recording.status.in_(["recording", "paused"]),
            )
            .order_by(Recording.created_at.desc())
            .first()
        )
        consent_rows = (
            db.query(RecordingConsent, User)
            .join(User, RecordingConsent.user_id == User.id)
            .filter(RecordingConsent.meeting_id == meeting.id)
            .all()
        )
        consents_payload = [
            {
                "user_id": u.id,
                "full_name": u.full_name,
                "status": c.status,
            }
            for c, u in consent_rows
        ]

        await self.safe_send(
            client.websocket,
            {
                "type": "room_state",
                "meeting": {
                    "meeting_code": meeting.meeting_code,
                    "title": meeting.title,
                    "status": meeting.status,
                    "is_locked": meeting.is_locked,
                    "waiting_room_enabled": meeting.waiting_room_enabled,
                    "host_id": meeting.host_id,
                },
                "peers": self.get_admitted_peers(meeting_code),
                "waiting_participants": waiting_list,
                "chat_history": chat_history,
                "recording_state": {
                    "recording_id": active_rec.id if active_rec else None,
                    "status": active_rec.status if active_rec else "idle",
                    "media_type": active_rec.media_type if active_rec else None,
                    "started_at": ensure_utc(active_rec.started_at).isoformat()
                    if active_rec and active_rec.started_at
                    else None,
                    "consents": consents_payload,
                },
            },
        )

        # Notify existing peers that a new peer joined
        await self.broadcast_admitted(
            meeting_code,
            {"type": "peer_joined", "peer": client.to_peer_dict()},
            exclude_user_id=client.user_id,
        )

    async def add_waiting(self, meeting_code: str, client: ConnectedClient, host_id: int) -> None:
        existing = self.waiting.get(meeting_code, {}).get(client.user_id)
        if existing is not None:
            try:
                await existing.websocket.close(code=4000, reason="Replaced by new connection")
            except Exception:
                pass

        self.waiting.setdefault(meeting_code, {})[client.user_id] = client
        await self.safe_send(
            client.websocket,
            {
                "type": "waiting_room",
                "message": "Waiting for the host to admit you into the meeting.",
            },
        )
        await self.send_to_admitted_user(
            meeting_code,
            host_id,
            {
                "type": "waiting_participant_joined",
                "participant": {
                    "user_id": client.user_id,
                    "full_name": client.full_name,
                    "avatar_url": client.avatar_url,
                },
            },
        )

    async def promote_waiting_user(self, meeting_code: str, user_id: int, db: Session, meeting: Meeting) -> None:
        waiting_room = self.waiting.get(meeting_code, {})
        client = waiting_room.pop(user_id, None)
        if not waiting_room and meeting_code in self.waiting:
            self.waiting.pop(meeting_code, None)

        if client is not None:
            await self.safe_send(client.websocket, {"type": "admitted"})
            await self.add_admitted(meeting_code, client, db, meeting)

    async def reject_or_remove_user(
        self, meeting_code: str, user_id: int, event_type: str, reason: str
    ) -> None:
        # Check waiting room first
        w_room = self.waiting.get(meeting_code, {})
        w_client = w_room.pop(user_id, None)
        if not w_room and meeting_code in self.waiting:
            self.waiting.pop(meeting_code, None)
        if w_client is not None:
            await self.safe_send(w_client.websocket, {"type": event_type, "message": reason})
            try:
                await w_client.websocket.close(code=4003, reason=reason)
            except Exception:
                pass

        # Check admitted room
        a_room = self.admitted.get(meeting_code, {})
        a_client = a_room.pop(user_id, None)
        if not a_room and meeting_code in self.admitted:
            self.admitted.pop(meeting_code, None)
        if a_client is not None:
            await self.safe_send(a_client.websocket, {"type": event_type, "message": reason})
            try:
                await a_client.websocket.close(code=4003, reason=reason)
            except Exception:
                pass
            await self.broadcast_admitted(
                meeting_code,
                {"type": "peer_left", "user_id": user_id},
            )

    async def force_mute_user(self, meeting_code: str, user_id: int) -> None:
        client = self.admitted.get(meeting_code, {}).get(user_id)
        if client is not None:
            client.mic_enabled = False
            await self.safe_send(
                client.websocket,
                {"type": "host_muted_you", "message": "The host muted your microphone."},
            )
            await self.broadcast_admitted(
                meeting_code,
                {
                    "type": "peer_media_state",
                    "user_id": user_id,
                    "mic_enabled": client.mic_enabled,
                    "camera_enabled": client.camera_enabled,
                    "screen_sharing": client.screen_sharing,
                },
            )

    async def notify_lock_changed(self, meeting_code: str, is_locked: bool) -> None:
        await self.broadcast_admitted(
            meeting_code,
            {"type": "meeting_lock_changed", "is_locked": is_locked},
        )

    async def broadcast_recording_event(self, meeting_code: str, payload: dict) -> None:
        await self.broadcast_admitted(meeting_code, payload)

    async def end_room(self, meeting_code: str) -> None:
        for pool in (self.admitted.pop(meeting_code, {}), self.waiting.pop(meeting_code, {})):
            for client in pool.values():
                await self.safe_send(
                    client.websocket,
                    {"type": "meeting_ended", "message": "The host has ended the meeting."},
                )
                try:
                    await client.websocket.close(code=1000, reason="Meeting ended")
                except Exception:
                    pass

    async def disconnect(self, meeting_code: str, user_id: int, websocket: WebSocket) -> None:
        w_room = self.waiting.get(meeting_code, {})
        if user_id in w_room and w_room[user_id].websocket is websocket:
            w_room.pop(user_id, None)
            if not w_room:
                self.waiting.pop(meeting_code, None)

        a_room = self.admitted.get(meeting_code, {})
        if user_id in a_room and a_room[user_id].websocket is websocket:
            a_room.pop(user_id, None)
            if not a_room:
                self.admitted.pop(meeting_code, None)
            await self.broadcast_admitted(
                meeting_code,
                {"type": "peer_left", "user_id": user_id},
            )


room_manager = RoomConnectionManager()


def _authenticate_ws_token(token: str | None, db: Session) -> User | None:
    """Validate Bearer JWT and active SQLite session for WebSocket handshake."""
    if not token:
        return None
    try:
        payload = decode_access_token(token)
        user_id = int(payload["sub"])
        jti = str(payload["jti"])
    except (InvalidTokenError, ValueError, KeyError):
        return None

    session = (
        db.query(UserSession)
        .filter(UserSession.jti == jti, UserSession.user_id == user_id)
        .first()
    )
    if session is None or session.is_revoked or ensure_utc(session.expires_at) <= datetime.now(timezone.utc):
        return None

    user = db.query(User).filter(User.id == user_id, User.is_active.is_(True)).first()
    return user


@contextmanager
def _ws_db_session(websocket: WebSocket):
    """Yield a DB session respecting FastAPI dependency overrides for testing."""
    db_provider = websocket.app.dependency_overrides.get(get_db, get_db)
    gen = db_provider()
    db = next(gen)
    try:
        yield db
    finally:
        try:
            next(gen)
        except StopIteration:
            pass


@router.websocket("/ws/meetings/{meeting_code}")
async def meeting_websocket(websocket: WebSocket, meeting_code: str) -> None:
    """Real-time signaling, waiting room, chat, and host control WebSocket."""
    token = websocket.query_params.get("token")

    try:
        normalized_code = validate_meeting_code_format(meeting_code)
    except ValueError:
        await websocket.close(code=4004, reason="Invalid meeting code")
        return

    with _ws_db_session(websocket) as db:
        user = _authenticate_ws_token(token, db)
        if user is None:
            await websocket.close(code=4001, reason="Unauthorized")
            return

        meeting = db.query(Meeting).filter(Meeting.meeting_code == normalized_code).first()
        if meeting is None or meeting.status == "completed":
            await websocket.close(code=4004, reason="Meeting not found or already completed")
            return

        participant = (
            db.query(MeetingParticipant)
            .filter(
                MeetingParticipant.meeting_id == meeting.id,
                MeetingParticipant.user_id == user.id,
            )
            .first()
        )
        if participant is None or participant.status not in ("admitted", "waiting"):
            await websocket.close(code=4003, reason="Not authorized to access this room")
            return

        await websocket.accept()

        client = ConnectedClient(
            websocket=websocket,
            user_id=user.id,
            full_name=user.full_name,
            avatar_url=user.avatar_url,
            role=participant.role,
            mic_enabled=not participant.is_muted_by_host,
        )

        if participant.status == "waiting":
            await room_manager.add_waiting(normalized_code, client, meeting.host_id)
        else:
            await room_manager.add_admitted(normalized_code, client, db, meeting)

    try:
        while True:
            data = await websocket.receive_json()
            msg_type = data.get("type")

            # Verify the sender is currently admitted before relaying room actions
            admitted_client = room_manager.admitted.get(normalized_code, {}).get(user.id)
            if admitted_client is None:
                continue

            if msg_type in ("webrtc_offer", "webrtc_answer", "webrtc_ice_candidate"):
                target_user_id = data.get("target_user_id")
                if not isinstance(target_user_id, int):
                    continue
                relay_payload = {
                    "type": msg_type,
                    "from_user_id": user.id,
                    "from_name": user.full_name,
                }
                if "sdp" in data:
                    relay_payload["sdp"] = data["sdp"]
                if "candidate" in data:
                    relay_payload["candidate"] = data["candidate"]
                await room_manager.send_to_admitted_user(normalized_code, target_user_id, relay_payload)

            elif msg_type == "media_state":
                admitted_client.mic_enabled = bool(data.get("mic_enabled", admitted_client.mic_enabled))
                admitted_client.camera_enabled = bool(
                    data.get("camera_enabled", admitted_client.camera_enabled)
                )
                admitted_client.screen_sharing = bool(
                    data.get("screen_sharing", admitted_client.screen_sharing)
                )
                await room_manager.broadcast_admitted(
                    normalized_code,
                    {
                        "type": "peer_media_state",
                        "user_id": user.id,
                        "mic_enabled": admitted_client.mic_enabled,
                        "camera_enabled": admitted_client.camera_enabled,
                        "screen_sharing": admitted_client.screen_sharing,
                    },
                    exclude_user_id=user.id,
                )

            elif msg_type == "chat_message":
                raw_content = str(data.get("content") or "").strip()
                if not raw_content or len(raw_content) > 2000:
                    await room_manager.safe_send(
                        websocket,
                        {"type": "error", "message": "Chat message must be between 1 and 2000 characters."},
                    )
                    continue

                from datetime import timedelta

                with _ws_db_session(websocket) as db:
                    meeting = db.query(Meeting).filter(Meeting.meeting_code == normalized_code).first()
                    if meeting is None:
                        continue

                    # Spam flood moderation: block >5 messages in 10s or 3 identical consecutive messages
                    recent_cutoff = datetime.now(timezone.utc) - timedelta(seconds=10)
                    recent_user_msgs = (
                        db.query(MeetingChatMessage)
                        .filter(
                            MeetingChatMessage.meeting_id == meeting.id,
                            MeetingChatMessage.sender_id == user.id,
                        )
                        .order_by(MeetingChatMessage.created_at.desc())
                        .limit(6)
                        .all()
                    )
                    burst_count = sum(
                        1 for m in recent_user_msgs if ensure_utc(m.created_at) >= recent_cutoff
                    )
                    repeat_count = sum(
                        1 for m in recent_user_msgs[:3] if m.content.strip().lower() == raw_content.lower()
                    )
                    if burst_count >= 5 or repeat_count >= 3:
                        from app.models.issue import MeetingIssue

                        spam_issue = MeetingIssue(
                            meeting_id=meeting.id,
                            created_by_id=user.id,
                            category="spam_repetition",
                            severity="medium",
                            title="Chat spam or message flooding detected",
                            explanation=(
                                f"Participant {user.full_name} sent rapid or repeated identical chat messages "
                                "and was rate-limited by live chat moderation."
                            ),
                            evidence_quote=raw_content[:300],
                            speaker_label=user.full_name,
                            timestamp="live",
                            sensitivity="medium",
                            detection_source="rule",
                            status="open",
                        )
                        db.add(spam_issue)
                        db.commit()
                        await room_manager.safe_send(
                            websocket,
                            {
                                "type": "error",
                                "message": "Message blocked by chat moderation (spam/flood limit).",
                            },
                        )
                        continue

                    msg = MeetingChatMessage(
                        meeting_id=meeting.id,
                        sender_id=user.id,
                        sender_name=user.full_name,
                        content=raw_content,
                    )
                    db.add(msg)
                    db.commit()
                    db.refresh(msg)

                    outbound = {
                        "type": "chat_message",
                        "message": {
                            "id": msg.id,
                            "meeting_id": msg.meeting_id,
                            "sender_id": msg.sender_id,
                            "sender_name": msg.sender_name,
                            "content": msg.content,
                            "created_at": ensure_utc(msg.created_at).isoformat(),
                        },
                    }
                await room_manager.broadcast_admitted(normalized_code, outbound)

                # Non-blocking real-time safety & unwanted content check on live meeting chat
                try:
                    with _ws_db_session(websocket) as db:
                        meeting = db.query(Meeting).filter(Meeting.meeting_code == normalized_code).first()
                        sender = (
                            db.query(User)
                            .options()
                            .filter(User.id == user.id)
                            .first()
                        )
                        if meeting and sender:
                            from app.services import issue_service

                            alerts = issue_service.check_realtime_meeting_utterance(
                                meeting=meeting,
                                text=raw_content,
                                speaker_label=user.full_name,
                                timestamp="live",
                                current_user=sender,
                                db=db,
                            )
                            if alerts:
                                await room_manager.broadcast_admitted(
                                    normalized_code,
                                    {
                                        "type": "issue_alert",
                                        "alerts": [a.model_dump(mode="json") for a in alerts],
                                    },
                                )
                except Exception as exc:
                    logger.warning("Non-blocking live chat issue check skipped: %s", exc)

    except WebSocketDisconnect:
        await room_manager.disconnect(normalized_code, user.id, websocket)
    except Exception as exc:
        logger.exception("WebSocket error in room %s: %s", normalized_code, exc)
        await room_manager.disconnect(normalized_code, user.id, websocket)
