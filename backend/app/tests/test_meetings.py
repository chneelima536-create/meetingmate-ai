"""Phase 3 tests for Meetings REST API, Host Controls, Waiting Room, and WebSocket Signaling."""

from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker
from starlette.websockets import WebSocketDisconnect

from app.database.base import Base
from app.database.connection import get_db
from app.main import app as fastapi_app
from app.websocket.signaling import room_manager


@pytest.fixture()
def test_client(tmp_path: Path):
    """Isolated SQLite DB and clean WebSocket room manager per test."""
    room_manager.admitted.clear()
    room_manager.waiting.clear()

    db_file = tmp_path / "test_meetings.db"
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

    fastapi_app.dependency_overrides[get_db] = override_get_db
    with TestClient(fastapi_app) as client:
        yield client

    fastapi_app.dependency_overrides.clear()
    room_manager.admitted.clear()
    room_manager.waiting.clear()
    test_engine.dispose()


def _create_user(client: TestClient, name: str, email: str) -> tuple[str, int]:
    res = client.post(
        "/api/auth/register",
        json={
            "full_name": name,
            "email": email,
            "password": "Password123",
            "preferred_language": "en",
        },
    )
    assert res.status_code == 201
    data = res.json()
    return data["access_token"], data["user"]["id"]


def test_create_meeting_and_dashboard_counts(test_client: TestClient) -> None:
    host_token, _ = _create_user(test_client, "Host User", "host@meetmind.ai")
    headers = {"Authorization": f"Bearer {host_token}"}

    res = test_client.post(
        "/api/meetings",
        headers=headers,
        json={
            "title": "Architecture Sync",
            "description": "Weekly engineering review",
            "waiting_room_enabled": True,
            "start_immediately": True,
            "language": "te",
        },
    )
    assert res.status_code == 201
    meeting = res.json()
    assert meeting["meeting_code"].startswith("mm-")
    assert meeting["status"] == "active"
    assert meeting["my_role"] == "host"
    assert len(meeting["invitations"]) == 1
    assert meeting["invite_link"]

    dash = test_client.get("/api/dashboard/overview", headers=headers)
    assert dash.status_code == 200
    assert dash.json()["stats"]["total_meetings"] == 1
    assert dash.json()["stats"]["upcoming_meetings"] == 1


def test_unauthorized_access_and_host_only_controls(test_client: TestClient) -> None:
    host_token, _ = _create_user(test_client, "Host A", "hosta@meetmind.ai")
    guest_token, guest_id = _create_user(test_client, "Guest B", "guestb@meetmind.ai")

    # Unauthenticated cannot create meeting
    assert test_client.post("/api/meetings", json={"title": "Test"}).status_code == 401

    created = test_client.post(
        "/api/meetings",
        headers={"Authorization": f"Bearer {host_token}"},
        json={"title": "Private Review", "waiting_room_enabled": True},
    ).json()
    code = created["meeting_code"]

    guest_headers = {"Authorization": f"Bearer {guest_token}"}
    # Guest before joining cannot read chat history, ice-config, or trigger host actions
    assert test_client.get(f"/api/meetings/{code}/messages", headers=guest_headers).status_code == 403
    assert test_client.get(f"/api/meetings/{code}/ice-config", headers=guest_headers).status_code == 403
    assert test_client.post(f"/api/meetings/{code}/end", headers=guest_headers).status_code == 403
    assert (
        test_client.post(
            f"/api/meetings/{code}/lock",
            headers=guest_headers,
            json={"is_locked": True},
        ).status_code
        == 403
    )

    # Invalid WS token rejected
    with pytest.raises(WebSocketDisconnect):
        with test_client.websocket_connect(f"/ws/meetings/{code}?token=invalid-jwt"):
            pass

    # Guest not yet joined cannot open WS
    with pytest.raises(WebSocketDisconnect):
        with test_client.websocket_connect(f"/ws/meetings/{code}?token={guest_token}"):
            pass

    # Host locks meeting -> guest cannot join
    lock_res = test_client.post(
        f"/api/meetings/{code}/lock",
        headers={"Authorization": f"Bearer {host_token}"},
        json={"is_locked": True},
    )
    assert lock_res.status_code == 200
    assert lock_res.json()["is_locked"] is True

    join_locked = test_client.post(f"/api/meetings/{code}/join", headers=guest_headers)
    assert join_locked.status_code == 403
    assert guest_id


def test_waiting_room_webrtc_signaling_chat_and_host_controls(test_client: TestClient) -> None:
    host_token, host_id = _create_user(test_client, "Host One", "host1@meetmind.ai")
    guest_token, guest_id = _create_user(test_client, "Guest Two", "guest2@meetmind.ai")

    host_headers = {"Authorization": f"Bearer {host_token}"}
    guest_headers = {"Authorization": f"Bearer {guest_token}"}

    created = test_client.post(
        "/api/meetings",
        headers=host_headers,
        json={"title": "Sprint Standup", "waiting_room_enabled": True, "start_immediately": True},
    ).json()
    code = created["meeting_code"]
    invite_token = created["invitations"][0]["invite_token"]

    # Host joins
    host_join = test_client.post(f"/api/meetings/{code}/join", headers=host_headers)
    assert host_join.status_code == 200
    assert host_join.json()["participant_status"] == "admitted"
    assert len(host_join.json()["ice_servers"]) >= 1

    # Guest joins with invitation token -> placed in waiting room
    guest_join = test_client.post(
        f"/api/meetings/{code}/join",
        headers=guest_headers,
        json={"invite_token": invite_token},
    )
    assert guest_join.status_code == 200
    assert guest_join.json()["participant_status"] == "waiting"

    with test_client.websocket_connect(f"/ws/meetings/{code}?token={host_token}") as host_ws:
        host_init = host_ws.receive_json()
        assert host_init["type"] == "room_state"
        assert len(host_init["waiting_participants"]) == 1
        assert host_init["waiting_participants"][0]["user_id"] == guest_id

        with test_client.websocket_connect(f"/ws/meetings/{code}?token={guest_token}") as guest_ws:
            guest_wait = guest_ws.receive_json()
            assert guest_wait["type"] == "waiting_room"

            host_notice = host_ws.receive_json()
            assert host_notice["type"] == "waiting_participant_joined"

            # Host admits guest
            admit = test_client.post(
                f"/api/meetings/{code}/participants/action",
                headers=host_headers,
                json={"user_id": guest_id, "action": "admit"},
            )
            assert admit.status_code == 200

            assert guest_ws.receive_json()["type"] == "admitted"
            guest_state = guest_ws.receive_json()
            assert guest_state["type"] == "room_state"
            assert len(guest_state["peers"]) == 2

            peer_joined = host_ws.receive_json()
            assert peer_joined["type"] == "peer_joined"
            assert peer_joined["peer"]["user_id"] == guest_id

            # WebRTC Offer / Answer / ICE relay
            guest_ws.send_json(
                {
                    "type": "webrtc_offer",
                    "target_user_id": host_id,
                    "sdp": {"type": "offer", "sdp": "v=0-fake-offer"},
                }
            )
            relayed_offer = host_ws.receive_json()
            assert relayed_offer["type"] == "webrtc_offer"
            assert relayed_offer["from_user_id"] == guest_id

            host_ws.send_json(
                {
                    "type": "webrtc_answer",
                    "target_user_id": guest_id,
                    "sdp": {"type": "answer", "sdp": "v=0-fake-answer"},
                }
            )
            relayed_answer = guest_ws.receive_json()
            assert relayed_answer["type"] == "webrtc_answer"
            assert relayed_answer["from_user_id"] == host_id

            # Media state relay (screen share + mic mute)
            guest_ws.send_json(
                {
                    "type": "media_state",
                    "mic_enabled": False,
                    "camera_enabled": True,
                    "screen_sharing": True,
                }
            )
            media_update = host_ws.receive_json()
            assert media_update["type"] == "peer_media_state"
            assert media_update["mic_enabled"] is False
            assert media_update["screen_sharing"] is True

            # Empty chat rejected
            guest_ws.send_json({"type": "chat_message", "content": "   "})
            err_msg = guest_ws.receive_json()
            assert err_msg["type"] == "error"

            # Real chat persisted & broadcast
            guest_ws.send_json({"type": "chat_message", "content": "Hello team!"})
            host_chat = host_ws.receive_json()
            guest_chat = guest_ws.receive_json()
            assert host_chat["type"] == "chat_message"
            assert host_chat["message"]["content"] == "Hello team!"
            assert guest_chat["message"]["sender_name"] == "Guest Two"

            # Verify persisted chat via REST
            history = test_client.get(f"/api/meetings/{code}/messages", headers=guest_headers)
            assert history.status_code == 200
            assert len(history.json()) == 1
            assert history.json()[0]["content"] == "Hello team!"

            # Host mutes participant
            mute_res = test_client.post(
                f"/api/meetings/{code}/participants/action",
                headers=host_headers,
                json={"user_id": guest_id, "action": "mute"},
            )
            assert mute_res.status_code == 200
            assert guest_ws.receive_json()["type"] == "host_muted_you"
            assert guest_ws.receive_json()["type"] == "peer_media_state"
            assert host_ws.receive_json()["type"] == "peer_media_state"

            # Host ends meeting
            end_res = test_client.post(f"/api/meetings/{code}/end", headers=host_headers)
            assert end_res.status_code == 200
            assert end_res.json()["status"] == "completed"
            assert host_ws.receive_json()["type"] == "meeting_ended"
            assert guest_ws.receive_json()["type"] == "meeting_ended"
