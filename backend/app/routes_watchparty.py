"""Watch Party: see watchparty.py for how rooms, state and broadcasting work.

- POST /api/watchparty/rooms                Start a watch party for a video (gives an invite code).
- GET  /api/watchparty/rooms/{code}         A room's playback state, video and who's in it.
- POST /api/watchparty/rooms/{code}/state   Play / pause / seek / heartbeat over plain HTTP.
- WS   /api/watchparty/ws/{code}            Live connection: instant sync with everyone in the room.
"""

from typing import Annotated, Literal

import anyio
from fastapi import APIRouter, HTTPException, Query, WebSocket
from pydantic import BaseModel, Field

from app import auth, watchparty
from app.deps import MAX_ROW_ID, User, check_viewable

router = APIRouter()


class CreateRoomIn(BaseModel):
    """What's needed to start a watch party."""

    media_id: int = Field(ge=1, le=MAX_ROW_ID, description="The video to watch together")
    host_label: str | None = Field(default=None, max_length=200, description='e.g. "Movie night"')
    display_name: str | None = Field(default=None, max_length=200, description="Your name in the room")


class RoomStateIn(BaseModel):
    """A playback change sent over plain HTTP (same meaning as a WebSocket message)."""

    # allow_inf_nan=False: "infinity" or "not a number" positions are refused.
    position_seconds: float | None = Field(default=None, ge=0, allow_inf_nan=False)
    is_playing: bool | None = None
    # Optional: without it, "play"/"pause" is worked out from is_playing,
    # and a position alone means "seek".
    event_type: Literal["play", "pause", "seek", "heartbeat"] | None = None
    member_id: int | None = Field(default=None, ge=1, le=MAX_ROW_ID, description="Your member id, if you have one")
    client_id: str | None = Field(default=None, max_length=64, description="Echoed back to spot your own change")
    media_id: int | None = Field(
        default=None, ge=1, le=MAX_ROW_ID, description="The episode this is for; refused (409) if the party moved on"
    )

    def resolved_event(self) -> str:
        if self.event_type is not None:
            return self.event_type
        if self.is_playing is not None:
            return "play" if self.is_playing else "pause"
        return "seek" if self.position_seconds is not None else "heartbeat"


@router.post("/api/watchparty/rooms", status_code=201)
async def create_watch_party(body: CreateRoomIn, user: User) -> dict:
    """Start a watch party for a video. Returns the room (with its invite code) and your member id.

    404 if the video isn't in the catalog; 429 after MAX_ROOMS_PER_HOUR rooms in an hour.
    """
    await anyio.to_thread.run_sync(check_viewable, user, body.media_id)
    watchparty.check_room_allowance(user.id)
    name = body.display_name or user.display_name
    room, member = await watchparty.run_db(watchparty.create_room, body.media_id, body.host_label, name, user.id)
    return {"room": room, "member": member}


@router.get("/api/watchparty/rooms/{room_code}")
async def get_watch_party(room_code: str, user: User) -> dict:
    """A room's playback state, its video, and who's in it (404 for an unknown code)."""
    code = watchparty.normalize_code(room_code)
    state = await watchparty.run_db(watchparty.get_room_state, code, watchparty.hub.connected_member_ids(code))
    # Checked against the state being returned, so it can't describe an
    # episode that this person may not see.
    await anyio.to_thread.run_sync(check_viewable, user, state["media"]["id"])
    return state


@router.post("/api/watchparty/rooms/{room_code}/state")
async def update_watch_party(room_code: str, body: RoomStateIn, user: User) -> dict:
    """Play, pause, seek (or heartbeat) over plain HTTP, for clients without a WebSocket.

    The change is saved, then sent to everyone connected to the room by
    WebSocket. 404 for an unknown code.
    """
    code = watchparty.normalize_code(room_code)
    await _check_party_viewable(user, code)
    event_type = body.resolved_event()
    # Only your own member id counts; someone else's is ignored (as if none was sent).
    member_id = None
    if body.member_id is not None:
        member_id = await watchparty.run_db(watchparty.own_member, code, body.member_id, user.id)
    state, changed = await watchparty.run_db(
        watchparty.apply_event,
        code,
        event_type,
        body.position_seconds,
        body.is_playing,
        member_id,
        watchparty.hub.connected_member_ids(code),
        body.media_id,
        # The kids' lock is checked again inside the change, under the room's
        # lock: the episode may switch after the check above (CodeRabbit).
        auth.allowed_certifications(user),
    )
    if changed:
        message = {
            "type": "state",
            "event_type": event_type,
            "source_member_id": member_id,
            "client_id": body.client_id,
            "room": state,
        }
        await watchparty.hub.broadcast(code, message)
    return {"changed": changed, "event_type": event_type, "room": state}


@router.websocket("/api/watchparty/ws/{room_code}")
async def watch_party_socket(
    websocket: WebSocket,
    room_code: str,
    user: User,
    display_name: Annotated[str | None, Query(max_length=200)] = None,
    member_id: Annotated[int | None, Query(ge=1, le=MAX_ROW_ID)] = None,
    client_id: Annotated[str | None, Query(max_length=64)] = None,
) -> None:
    """Live connection to a watch party (see watchparty.handle_websocket for the messages).

    Optional query parameters: display_name (your name), member_id (the id
    you got when creating the room, to keep it), client_id (any short text,
    echoed back with your changes).
    """
    try:
        await _check_party_viewable(user, watchparty.normalize_code(room_code))
    except (watchparty.WatchPartyError, HTTPException):
        # Unknown room, or (kids' lock) a video this person may not see: the
        # same answer either way, so a kid can't tell such a party exists.
        await websocket.accept()
        await websocket.send_json({"type": "error", "detail": watchparty.ROOM_NOT_FOUND})
        await websocket.close(code=watchparty.CLOSE_ROOM_NOT_FOUND, reason=watchparty.ROOM_NOT_FOUND)
        return
    await watchparty.handle_websocket(
        websocket,
        room_code,
        display_name or user.display_name,
        member_id,
        client_id,
        user.id,
        auth.allowed_certifications(user),
    )


async def _check_party_viewable(user, code: str | None) -> None:
    """Kids' lock for Watch Party: 404 if the room's video is above this person's level."""
    if auth.allowed_certifications(user) is None:
        return
    state = await watchparty.run_db(watchparty.get_room_state, code, set())
    try:
        await anyio.to_thread.run_sync(check_viewable, user, state["media"]["id"])
    except HTTPException as error:
        raise watchparty.WatchPartyError(404, watchparty.ROOM_NOT_FOUND) from error
