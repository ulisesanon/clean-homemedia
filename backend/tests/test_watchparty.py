"""Watch Party rooms (watchparty.py): state changes, members and the live connection."""

import threading

import anyio
import pytest
from sqlalchemy import select
from starlette.websockets import WebSocketDisconnect

from app import watchparty
from app.db import SessionLocal
from app.models import MediaItem, WatchPartyRoom
from tests.conftest import FRONTEND_ORIGIN, add_video, sign_in

pytestmark = pytest.mark.usefixtures("empty_db")

HEADERS = {"Origin": FRONTEND_ORIGIN}


@pytest.fixture(autouse=True)
def no_room_allowance_carry_over():
    watchparty._rooms_started.clear()
    yield
    watchparty._rooms_started.clear()


def _new_room(client, media_id: int, name: str = "Host") -> dict:
    answer = client.post("/api/watchparty/rooms", json={"media_id": media_id, "display_name": name}, headers=HEADERS)
    assert answer.status_code == 201, answer.text
    return answer.json()


def _post_state(client, code: str, **body) -> dict:
    answer = client.post(f"/api/watchparty/rooms/{code}/state", json=body, headers=HEADERS)
    assert answer.status_code == 200, answer.text
    return answer.json()


def _socket(client, code: str, **params):
    query = "&".join(f"{k}={v}" for k, v in params.items())
    # A full address: the backend only answers to "localhost" (TrustedHostMiddleware),
    # and the test client would otherwise call itself "testserver".
    return client.websocket_connect(f"ws://localhost/api/watchparty/ws/{code}?{query}", headers=HEADERS)


# ---------------------------------------------------------------------------
# State over plain HTTP
# ---------------------------------------------------------------------------


def test_new_room_has_a_readable_code_and_starts_paused(admin):
    created = _new_room(admin, add_video(duration_seconds=600.0))
    room = created["room"]
    assert len(room["room_code"]) == watchparty.CODE_LENGTH
    assert set(room["room_code"]) <= set(watchparty.CODE_ALPHABET)
    assert room["is_playing"] is False
    assert room["position_seconds"] == 0
    assert room["state_version"] == 0
    assert created["member"]["display_name"] == "Host"


def test_only_play_pause_and_seek_change_the_state(admin):
    code = _new_room(admin, add_video(duration_seconds=600.0))["room"]["room_code"]

    played = _post_state(admin, code, event_type="play", position_seconds=10)
    assert played["changed"] is True
    assert played["room"]["state_version"] == 1
    assert played["room"]["is_playing"] is True

    heartbeat = _post_state(admin, code, event_type="heartbeat", position_seconds=99)
    assert heartbeat["changed"] is False
    assert heartbeat["room"]["state_version"] == 1  # a heartbeat never moves anyone
    assert heartbeat["room"]["position_seconds"] == 10

    seeked = _post_state(admin, code, position_seconds=120)  # a position alone means "seek"
    assert seeked["event_type"] == "seek"
    assert seeked["room"]["state_version"] == 2
    assert seeked["room"]["is_playing"] is True  # a seek keeps playing

    paused = _post_state(admin, code, is_playing=False)
    assert paused["event_type"] == "pause"
    assert paused["room"]["state_version"] == 3
    assert paused["room"]["is_playing"] is False


def test_positions_stay_inside_the_video(admin):
    code = _new_room(admin, add_video(duration_seconds=600.0))["room"]["room_code"]
    assert _post_state(admin, code, event_type="seek", position_seconds=10_000)["room"]["position_seconds"] == 600
    for bad in [-1, "nan", "infinity"]:
        answer = admin.post(
            f"/api/watchparty/rooms/{code}/state", json={"event_type": "seek", "position_seconds": bad}, headers=HEADERS
        )
        assert answer.status_code == 422, bad


def test_codes_are_case_insensitive_and_unknown_codes_are_404(admin):
    code = _new_room(admin, add_video())["room"]["room_code"]
    assert admin.get(f"/api/watchparty/rooms/{code.lower()}").status_code == 200
    assert admin.get("/api/watchparty/rooms/ZZZZZZ").status_code == 404
    assert admin.get("/api/watchparty/rooms/not-a-code").status_code == 404
    answer = admin.post("/api/watchparty/rooms/ZZZZZZ/state", json={"event_type": "play"}, headers=HEADERS)
    assert answer.status_code == 404


def test_rooms_need_sign_in_and_a_known_video(admin):
    assert admin.post("/api/watchparty/rooms", json={"media_id": 999}, headers=HEADERS).status_code == 404
    media_id = add_video()
    code = _new_room(admin, media_id)["room"]["room_code"]
    admin.post("/api/auth/logout", headers=HEADERS)
    assert admin.get(f"/api/watchparty/rooms/{code}").status_code == 401
    assert admin.post("/api/watchparty/rooms", json={"media_id": media_id}, headers=HEADERS).status_code == 401


def test_too_many_rooms_in_an_hour(admin, monkeypatch):
    monkeypatch.setattr(watchparty, "MAX_ROOMS_PER_HOUR", 2)
    media_id = add_video()
    _new_room(admin, media_id)
    _new_room(admin, media_id)
    answer = admin.post("/api/watchparty/rooms", json={"media_id": media_id}, headers=HEADERS)
    assert answer.status_code == 429


def test_state_versions_stay_consecutive_under_simultaneous_changes(admin):
    from concurrent.futures import ThreadPoolExecutor

    code = _new_room(admin, add_video(duration_seconds=600.0))["room"]["room_code"]

    def seek(position):
        with SessionLocal() as db:
            state, _changed = watchparty.apply_event(db, code, "seek", float(position), None, None, set())
            return state["state_version"]

    with ThreadPoolExecutor(max_workers=5) as pool:
        versions = sorted(pool.map(seek, range(10, 60, 5)))
    assert versions == list(range(1, 11))


def test_kids_cant_see_a_party_for_a_video_above_their_level(admin):
    code = _new_room(admin, add_video("Grown-up film", certification="R"))["room"]["room_code"]
    kid = admin.post(
        "/api/users",
        json={"username": "kid", "display_name": "kid", "is_kid": True, "max_rating_level": 1},
        headers=HEADERS,
    ).json()
    admin.post("/api/auth/logout", headers=HEADERS)
    assert sign_in(admin, kid["id"]).status_code == 200
    assert admin.get(f"/api/watchparty/rooms/{code}").status_code == 404
    answer = admin.post(f"/api/watchparty/rooms/{code}/state", json={"event_type": "play"}, headers=HEADERS)
    assert answer.status_code == 404
    with _socket(admin, code) as ws:
        assert ws.receive_json() == {"type": "error", "detail": watchparty.ROOM_NOT_FOUND}
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == watchparty.CLOSE_ROOM_NOT_FOUND


def test_a_heartbeat_naming_an_old_episode_still_gets_a_sync(admin):
    first = _show_episode(1)
    code = _new_room(admin, first)["room"]["room_code"]
    with SessionLocal() as db:
        state, changed = watchparty.apply_event(db, code, "heartbeat", None, None, None, set(), first + 999)
    assert not changed and state["media"]["id"] == first


def test_a_kid_whose_level_is_lowered_loses_the_controls(admin):
    """Controls use the kid's level as it is now, not as it was at joining."""
    from app.models import User

    code = _new_room(admin, add_video("Family film", certification="PG"))["room"]["room_code"]
    kid = admin.post(
        "/api/users",
        json={"username": "kid", "display_name": "kid", "is_kid": True, "max_rating_level": 2},
        headers=HEADERS,
    ).json()
    admin.post("/api/auth/logout", headers=HEADERS)
    assert sign_in(admin, kid["id"]).status_code == 200
    with _socket(admin, code) as ws:
        assert ws.receive_json()["type"] == "snapshot"
        with SessionLocal() as db:
            db.execute(User.__table__.update().where(User.id == kid["id"]).values(max_rating_level=1))
            db.commit()
        ws.send_json({"type": "seek", "position_seconds": 5})
        assert ws.receive_json() == {"type": "error", "detail": watchparty.ROOM_NOT_FOUND}
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == watchparty.CLOSE_ROOM_NOT_FOUND


# ---------------------------------------------------------------------------
# Members
# ---------------------------------------------------------------------------


def test_a_member_id_is_reused_only_when_no_connection_holds_it(admin):
    code = _new_room(admin, add_video())["room"]["room_code"]
    with SessionLocal() as db:
        first = watchparty.join_room(db, code, "Ana", None, set())
    with SessionLocal() as db:
        # Coming back (nobody connected with that id): same member, new name kept.
        again = watchparty.join_room(db, code, "Ana B", first["id"], set())
    assert again == {"id": first["id"], "display_name": "Ana B"}
    with SessionLocal() as db:
        # A second tab while the first is still connected: a member of its own.
        second_tab = watchparty.join_room(db, code, "Ana", first["id"], {first["id"]})
    assert second_tab["id"] != first["id"]


class _FakeSocket:
    """Just enough of a WebSocket for handle_websocket, driven by the test."""

    def __init__(self) -> None:
        self.sent: list[dict] = []
        self.snapshot = anyio.Event()
        self._incoming = anyio.create_memory_object_stream(10)

    async def accept(self) -> None:
        pass

    async def send_json(self, message: dict) -> None:
        self.sent.append(message)
        if message["type"] == "snapshot":
            self.snapshot.set()

    async def receive(self) -> dict:
        return await self._incoming[1].receive()

    async def disconnect(self) -> None:
        await self._incoming[0].send({"type": "websocket.disconnect"})

    async def close(self, code: int = 1000, reason: str = "") -> None:
        pass


def test_a_quick_reconnect_with_the_same_member_id_keeps_the_viewer_listed(admin, monkeypatch):
    """The old connection's clean-up must not delete the member the new one took over.

    The old connection's database clean-up is made slow (it starts, then
    waits), and the new connection arrives in the middle of it every time, as
    with React's development mode reconnecting. Before the fix, the new
    connection reused the member and the late delete removed it from the room.
    """
    code = _new_room(admin, add_video())["room"]["room_code"]
    cleanup_started = threading.Event()
    cleanup_done = threading.Event()
    reconnect_chose_member = threading.Event()
    real_leave_room, real_join_room = watchparty.leave_room, watchparty.join_room

    def slow_leave_room(db, member_id):
        cleanup_started.set()
        # Without the fix the reconnect picks its member now, while this
        # delete is pending: wait for that, so the delete comes after it. With
        # the fix the reconnect waits for this clean-up, so this times out.
        reconnect_chose_member.wait(1)
        real_leave_room(db, member_id)
        cleanup_done.set()

    def watched_join_room(*args):
        try:
            return real_join_room(*args)
        finally:
            if cleanup_started.is_set():
                reconnect_chose_member.set()

    monkeypatch.setattr(watchparty, "leave_room", slow_leave_room)
    monkeypatch.setattr(watchparty, "join_room", watched_join_room)

    async def scenario() -> tuple[int, list[int]]:
        old, new = _FakeSocket(), _FakeSocket()
        async with anyio.create_task_group() as tasks:
            tasks.start_soon(watchparty.handle_websocket, old, code, "Host", None, "tab")
            await old.snapshot.wait()
            member_id = old.sent[0]["you"]["id"]
            await old.disconnect()
            # Wait (without blocking the event loop) until the clean-up is on
            # its way: the old connection has left the hub by then.
            while not cleanup_started.is_set():
                await anyio.sleep(0.01)
            tasks.start_soon(watchparty.handle_websocket, new, code, "Host", member_id, "tab")
            await new.snapshot.wait()
            me = new.sent[0]["you"]["id"]
            with anyio.fail_after(5):
                while not cleanup_done.is_set():
                    await anyio.sleep(0.01)
            state = await watchparty.run_db(watchparty.get_room_state, code, watchparty.hub.connected_member_ids(code))
            await new.disconnect()
        return me, [m["id"] for m in state["members"]]

    me, listed = anyio.run(scenario)
    assert me in listed


def test_a_member_of_another_room_isnt_borrowed(admin):
    media_id = add_video()
    room_a = _new_room(admin, media_id)
    room_b = _new_room(admin, media_id)["room"]["room_code"]
    with SessionLocal() as db:
        joined = watchparty.join_room(db, room_b, "Guest", room_a["member"]["id"], set())
    assert joined["id"] != room_a["member"]["id"]


def test_deleting_the_video_deletes_its_rooms(admin):
    from app.models import MediaItem, WatchPartyRoom

    media_id = add_video()
    _new_room(admin, media_id)
    with SessionLocal() as db:
        db.delete(db.get(MediaItem, media_id))
        db.commit()
        assert db.query(WatchPartyRoom).count() == 0


# ---------------------------------------------------------------------------
# The live connection (WebSocket)
# ---------------------------------------------------------------------------


def test_snapshot_comes_first_then_acks_and_syncs(admin):
    code = _new_room(admin, add_video(duration_seconds=600.0))["room"]["room_code"]
    with _socket(admin, code, display_name="Ana", client_id="tab1") as ws:
        snapshot = ws.receive_json()
        assert snapshot["type"] == "snapshot"
        assert snapshot["you"]["display_name"] == "Ana"
        assert snapshot["room"]["room_code"] == code
        me = snapshot["you"]["id"]
        assert me in [m["id"] for m in snapshot["room"]["members"] if m["connected"]]

        ws.send_json({"type": "play", "position_seconds": 30})
        ack = ws.receive_json()
        assert ack["type"] == "ack"
        assert ack["source_member_id"] == me
        assert ack["client_id"] == "tab1"
        assert ack["room"]["state_version"] == 1

        ws.send_json({"type": "heartbeat", "position_seconds": 500})
        sync = ws.receive_json()
        assert sync["type"] == "sync"
        assert sync["room"]["state_version"] == 1


def test_changes_reach_others_without_echoing_to_the_sender(admin):
    code = _new_room(admin, add_video(duration_seconds=600.0))["room"]["room_code"]
    with _socket(admin, code, display_name="Ana") as ana:
        ana_id = ana.receive_json()["you"]["id"]
        with _socket(admin, code, display_name="Ben") as ben:
            assert ben.receive_json()["type"] == "snapshot"
            joined = ana.receive_json()
            assert joined["type"] == "member_joined"
            assert joined["member"]["display_name"] == "Ben"

            ana.send_json({"type": "seek", "position_seconds": 42, "client_id": "a-1"})
            assert ana.receive_json()["type"] == "ack"
            state = ben.receive_json()
            assert state["type"] == "state"
            assert state["event_type"] == "seek"
            assert state["source_member_id"] == ana_id
            assert state["client_id"] == "a-1"
            assert state["room"]["position_seconds"] == 42

            # A change over plain HTTP reaches everyone connected.
            _post_state(admin, code, event_type="pause", member_id=ana_id)
            assert ana.receive_json()["type"] == "state"
            assert ben.receive_json()["type"] == "state"
        left = ana.receive_json()
        assert left["type"] == "member_left"
        assert left["member"]["display_name"] == "Ben"


def test_bad_messages_get_an_error_and_the_connection_stays_open(admin):
    code = _new_room(admin, add_video())["room"]["room_code"]
    with _socket(admin, code) as ws:
        ws.receive_json()
        for bad in [
            "not json",
            "[1, 2]",
            '{"type": "dance"}',
            '{"type": "seek"}',
            '{"type": "play", "is_playing": "yes"}',
        ]:
            ws.send_text(bad)
            answer = ws.receive_json()
            assert answer["type"] == "error", bad
        ws.send_text("x" * (watchparty.MAX_MESSAGE_CHARS + 1))
        assert ws.receive_json() == {"type": "error", "detail": "Message too large."}
        ws.send_bytes(b"\x00\x01")
        assert ws.receive_json()["type"] == "error"
        ws.send_json({"type": "pause"})
        assert ws.receive_json()["type"] == "ack"  # still working


def test_too_many_messages_are_slowed_down(admin, monkeypatch):
    monkeypatch.setattr(watchparty, "RATE_LIMIT_MESSAGES", 3)
    code = _new_room(admin, add_video())["room"]["room_code"]
    with _socket(admin, code) as ws:
        ws.receive_json()
        answers = []
        for _ in range(4):
            ws.send_json({"type": "heartbeat"})
            answers.append(ws.receive_json()["type"])
    assert answers == ["sync", "sync", "sync", "error"]


def test_unknown_room_closes_with_4404(admin):
    with _socket(admin, "ZZZZZZ") as ws:
        assert ws.receive_json() == {"type": "error", "detail": watchparty.ROOM_NOT_FOUND}
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_json()
    assert closed.value.code == watchparty.CLOSE_ROOM_NOT_FOUND


def test_socket_needs_sign_in_and_the_frontends_origin(admin):
    code = _new_room(admin, add_video())["room"]["room_code"]
    with (
        pytest.raises(WebSocketDisconnect),
        admin.websocket_connect(
            f"ws://localhost/api/watchparty/ws/{code}", headers={"Origin": "https://evil.example"}
        ) as ws,
    ):
        ws.receive_json()
    admin.post("/api/auth/logout", headers=HEADERS)
    with pytest.raises(WebSocketDisconnect), _socket(admin, code) as ws:
        ws.receive_json()


def _episode(number: int, certification: str) -> int:
    return add_video(
        f"Show S01E0{number}",
        media_type="episode",
        show_title="Show",
        season_number=1,
        episode_number=number,
        certification=certification,
    )


def test_next_episode_must_suit_everyone_watching(admin):
    """The next episode plays on every screen in the party, so a kid in the
    room blocks one above their level, whoever chose it."""
    first = _episode(1, "TV-Y")
    second = _episode(2, "TV-MA")
    host = _new_room(admin, first)
    code = host["room"]["room_code"]
    kid = admin.post(
        "/api/users",
        json={"username": "kid", "display_name": "kid", "is_kid": True, "max_rating_level": 1},
        headers=HEADERS,
    ).json()
    with SessionLocal() as db:
        kid_member = watchparty.join_room(db, code, "Kid", None, set(), kid["id"])
    connected = {host["member"]["id"], kid_member["id"]}
    with SessionLocal() as db, pytest.raises(watchparty.WatchPartyError) as refused:
        watchparty.apply_event(db, code, "media", None, None, None, connected, second)
    assert refused.value.status_code == 403
    with SessionLocal() as db:
        assert db.scalar(select(WatchPartyRoom.media_id).where(WatchPartyRoom.room_code == code)) == first
    # Once the kid has left, the adults may go on.
    with SessionLocal() as db:
        state, changed = watchparty.apply_event(db, code, "media", None, None, None, {host["member"]["id"]}, second)
    assert changed and state["media"]["id"] == second


def _show_episode(number: int, **fields) -> int:
    return add_video(
        f"Show S01E0{number}",
        media_type="episode",
        show_title=fields.pop("show_title", "Show"),
        season_number=1,
        episode_number=number,
        certification="TV-Y",
        **fields,
    )


def test_next_episode_skips_missing_files(admin):
    """The page hides a missing E2 and offers E3; the server must accept it."""
    from datetime import UTC, datetime

    first = _show_episode(1)
    _show_episode(2, missing_since=datetime.now(UTC))
    third = _show_episode(3)
    code = _new_room(admin, first)["room"]["room_code"]
    with SessionLocal() as db:
        state, changed = watchparty.apply_event(db, code, "media", None, None, None, set(), third)
    assert changed and state["media"]["id"] == third


def test_next_episode_groups_the_show_like_the_page(admin):
    """Unmatched episodes join the TMDB show with the same name (one-to-one),
    as showGroupKey does, so E2 (matched) follows E1 (not matched yet)."""
    first = _show_episode(1, show_title="The  Show")
    second = _show_episode(2, show_title="the show", tmdb_id=77, tmdb_type="tv")
    other = add_video(
        "Other S01E03",
        media_type="episode",
        show_title="Other",
        season_number=1,
        episode_number=3,
        certification="TV-Y",
    )
    code = _new_room(admin, first)["room"]["room_code"]
    with SessionLocal() as db, pytest.raises(watchparty.WatchPartyError):
        watchparty.apply_event(db, code, "media", None, None, None, set(), other)
    with SessionLocal() as db:
        state, changed = watchparty.apply_event(db, code, "media", None, None, None, set(), second)
    assert changed and state["media"]["id"] == second


def test_controls_for_an_old_episode_are_refused(admin):
    first = _show_episode(1)
    second = _show_episode(2)
    code = _new_room(admin, first)["room"]["room_code"]
    assert _post_state(admin, code, event_type="pause", media_id=first)["changed"] is True
    with SessionLocal() as db:
        watchparty.apply_event(db, code, "media", None, None, None, set(), second)
    late = admin.post(
        f"/api/watchparty/rooms/{code}/state",
        json={"event_type": "seek", "position_seconds": 50, "media_id": first},
        headers=HEADERS,
    )
    assert late.status_code == 409
    with SessionLocal() as db:
        room = db.scalar(select(WatchPartyRoom).where(WatchPartyRoom.room_code == code))
        assert room.position_seconds == 0.0  # the new episode didn't move
    assert _post_state(admin, code, event_type="seek", position_seconds=50, media_id=second)["changed"] is True


def test_a_kid_is_never_sent_an_episode_above_their_level(admin):
    """Each message carrying the room is checked per viewer."""
    connection = watchparty.Connection(websocket=None, member_id=1, display_name="Kid", allowed=["TV-Y", "G"])
    assert connection.may_see({"room": {"media": {"certification": "TV-Y"}}})
    assert not connection.may_see({"room": {"media": {"certification": "TV-MA"}}})
    assert not connection.may_see({"room": {"media": {"certification": None}}})
    assert connection.may_see({"type": "error", "detail": "x"})
    adult = watchparty.Connection(websocket=None, member_id=2, display_name="Adult")
    assert adult.may_see({"room": {"media": {"certification": "TV-MA"}}})


def test_a_kid_cannot_control_a_party_that_moved_above_their_level(admin):
    first = _show_episode(1)
    with SessionLocal() as db:
        code = watchparty.create_room(db, first, None, "Host", None)[0]["room_code"]
        db.execute(
            WatchPartyRoom.__table__.update()
            .where(WatchPartyRoom.room_code == code)
            .values(media_id=add_video("Grown-up", certification="R"))
        )
        db.commit()
    with SessionLocal() as db, pytest.raises(watchparty.WatchPartyError) as refused:
        watchparty.apply_event(db, code, "pause", None, None, None, set(), None, ["TV-Y"])
    assert refused.value.status_code == 404


class _RecordingSocket:
    def __init__(self):
        self.sent: list[dict] = []
        self.closed: int | None = None

    async def send_json(self, message):
        self.sent.append(message)

    async def close(self, code=1000, reason=""):
        self.closed = code


def test_an_overtaken_room_state_is_dropped_not_held_against_a_kid():
    """A late state for an episode above the kid's level, older than what the
    kid already has, is dropped instead of closing the kid's connection."""
    socket = _RecordingSocket()
    kid = watchparty.Connection(websocket=socket, member_id=9, display_name="Kid", allowed=["TV-Y"])
    hub = watchparty.RoomHub()
    hub.join("ROOM", kid)
    kid.delivered_version = 2  # the snapshot of the allowed episode

    def state(version, certification):
        return {"type": "state", "room": {"state_version": version, "media": {"certification": certification}}}

    assert anyio.run(hub.send, "ROOM", kid, state(1, "TV-MA")) is True
    assert socket.sent == [] and socket.closed is None
    assert anyio.run(hub.send, "ROOM", kid, state(3, "TV-Y")) is True
    assert len(socket.sent) == 1
    assert anyio.run(hub.send, "ROOM", kid, state(4, "TV-MA")) is False
    assert socket.closed == watchparty.CLOSE_ROOM_NOT_FOUND
    assert socket.sent[-1]["type"] == "error"


def test_a_kid_whose_level_was_raised_is_not_let_go(admin):
    """The level read at connection time is out of date once an adult raises
    it: the hub reads it again before closing the kid's connection."""
    kid_user = admin.post(
        "/api/users",
        json={"username": "kid", "display_name": "kid", "is_kid": True, "max_rating_level": 1},
        headers=HEADERS,
    ).json()
    assert admin.patch(f"/api/users/{kid_user['id']}", json={"max_rating_level": 2}, headers=HEADERS).status_code == 200
    socket = _RecordingSocket()
    kid = watchparty.Connection(
        websocket=socket, member_id=9, display_name="Kid", allowed=["TV-Y"], user_id=kid_user["id"]
    )
    hub = watchparty.RoomHub()
    hub.join("ROOM", kid)
    message = {"type": "state", "room": {"state_version": 1, "media": {"certification": "PG"}}}
    assert anyio.run(hub.send, "ROOM", kid, message) is True
    assert socket.closed is None and socket.sent == [message]
    assert "PG" in kid.allowed


def test_next_episode_counts_on_from_a_missing_current_episode(admin):
    from datetime import UTC, datetime

    first = _show_episode(1)
    second = _show_episode(2)
    code = _new_room(admin, first)["room"]["room_code"]
    with SessionLocal() as db:
        db.execute(MediaItem.__table__.update().where(MediaItem.id == first).values(missing_since=datetime.now(UTC)))
        db.commit()
    with SessionLocal() as db:
        state, changed = watchparty.apply_event(db, code, "media", None, None, None, set(), second)
    assert changed and state["media"]["id"] == second


def test_next_episode_follows_the_current_episodes_alias(admin):
    """E1 "Alpha" (unmatched) belongs to TMDB show 77 through E4 "Alpha";
    E2 "Beta" is also 77, so the page offers E2 after E1."""
    first = _show_episode(1, show_title="Alpha")
    second = _show_episode(2, show_title="Beta", tmdb_id=77, tmdb_type="tv")
    _show_episode(3, show_title="Alpha")
    _show_episode(4, show_title="Alpha", tmdb_id=77, tmdb_type="tv")
    code = _new_room(admin, first)["room"]["room_code"]
    with SessionLocal() as db:
        state, changed = watchparty.apply_event(db, code, "media", None, None, None, set(), second)
    assert changed and state["media"]["id"] == second


def test_next_episode_uses_the_episodes_a_kid_can_see(admin):
    """A restricted episode matched to another show doesn't make the name
    ambiguous for a kid, whose page never sees it."""
    first = _show_episode(1, show_title="Show")
    second = _show_episode(2, show_title="Show", tmdb_id=77, tmdb_type="tv")
    add_video(
        "Show S09E01",
        media_type="episode",
        show_title="Show",
        season_number=9,
        episode_number=1,
        certification="TV-MA",
        tmdb_id=88,
        tmdb_type="tv",
    )
    code = _new_room(admin, first)["room"]["room_code"]
    with SessionLocal() as db:
        state, changed = watchparty.apply_event(db, code, "media", None, None, None, set(), second, ["TV-Y"])
    assert changed and state["media"]["id"] == second
