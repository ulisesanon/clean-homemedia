"""Watch Party: several people watch the same video in step.

How it fits together:

1. A room (POST /api/watchparty/rooms) is created for one video and gets a
   short invite code like "K7QM2D". Anyone with the code can join.

2. Room state is saved in PostgreSQL (the watch_party_rooms table), not just
   in memory, so it survives a backend restart and the plain HTTP endpoints
   can read it. The state is stored as "at <updated_at> the video was at
   <position_seconds>, playing or paused". While it's playing, the current
   spot is worked out as position + time since updated_at, so nothing has to
   be saved every second; only actual changes (play, pause, seek) are saved.

3. Live updates go over a WebSocket (WS /api/watchparty/ws/{code}): a
   connection that stays open, so the server can push changes to everyone
   the moment they happen. The RoomHub below remembers which connections are
   in which room. When someone presses play, pause or seeks, the server saves
   the new state, then "broadcasts" it: sends it to every other connection in
   that room. A connection that has gone away, or stops answering, is
   dropped from the room without affecting anyone else (uvicorn's ping
   notices a silent one within about 40 seconds).

4. Plain HTTP fallback (POST /api/watchparty/rooms/{code}/state) does the
   same as a WebSocket message, for clients that can't keep a WebSocket open.

The server is the referee: every change gets the server's own timestamp
(clients' clocks can be wrong) and a state_version number that goes up by
one each time, so players can ignore a change that arrives late.

Note for players (the future web page): avoid echo loops. When a player
applies a change from the server (e.g. jumps to 12:30), its video element
fires its own "seeked"/"play" events. If the player reported those back as
new changes, every client would bounce the same change around for ever. So a
player should:
  - ignore messages it caused itself (source_member_id is its own id),
  - not report events that happened because it applied a server change,
  - only correct its position when it's off by more than a small threshold
    (say 1.5 seconds), using current_position_seconds and server_timestamp,
  - ignore any state whose state_version is lower than one it already has.

Limit: connections are tracked in this backend process's memory, so this
works with one backend process (as in docker-compose.yml). Several backend
processes would need a shared message channel (e.g. Redis) to broadcast.
"""

import asyncio
import contextlib
import json
import logging
import math
import re
import secrets
import time
import unicodedata
from collections import deque
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any

import anyio
from fastapi import WebSocket
from sqlalchemy import and_, delete, false, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.websockets import WebSocketDisconnect

from app import auth
from app.db import SessionLocal
from app.models import MediaItem, User, WatchPartyMember, WatchPartyRoom

logger = logging.getLogger("uvicorn.error")

# Invite codes: 6 characters without look-alikes (no 0/O, 1/I/L), so they're
# easy to read out loud. 31^6 is about 890 million possible codes, and codes
# are picked at random, so they can't be guessed by counting.
CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
CODE_LENGTH = 6
_CODE_PATTERN = re.compile(f"^[{CODE_ALPHABET}]{{{CODE_LENGTH}}}$")

EVENT_TYPES = ("play", "pause", "seek", "heartbeat", "media")
NAME_MAX_LENGTH = 50

# Someone counts as "active" if heard from in the last minute (or connected).
ACTIVE_SECONDS = 60
# Member rows not heard from for an hour (and not connected) are tidied away.
FORGET_MEMBERS_AFTER = timedelta(hours=1)
# A room nobody has used for this long is deleted (checked whenever a room is
# made), so old rooms don't pile up in the database.
FORGET_ROOMS_AFTER = timedelta(days=1)
# One person may start at most this many rooms per hour.
MAX_ROOMS_PER_HOUR = 20
# Heartbeats update "last seen" in the database at most this often.
LAST_SEEN_WRITE_SECONDS = 15
# A connection that can't take a message within this time is dropped, so one
# slow viewer can't hold up everyone else. (A backstop: in practice uvicorn
# queues outgoing messages rather than making a send wait, and its built-in
# ping, every 20 s with 20 s to answer, closes a frozen or vanished viewer
# within about 40 s. Measured: a silent viewer was dropped after 40 s.)
SEND_TIMEOUT_SECONDS = 5
# Biggest message accepted from a client (they're small JSON objects).
MAX_MESSAGE_CHARS = 4096
# At most this many messages per connection in RATE_WINDOW_SECONDS; more are
# refused (players should send a seek when dragging stops, not on every pixel).
RATE_LIMIT_MESSAGES = 20
RATE_WINDOW_SECONDS = 5

# WebSocket close codes (4000-4999 are free for applications to use).
CLOSE_ROOM_NOT_FOUND = 4404
EPISODE_CHANGED = "The party has moved on to another episode."


class WatchPartyError(Exception):
    """A problem to report to the client, with the HTTP status to use."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


ROOM_NOT_FOUND = "No watch party with that code."


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def utcnow() -> datetime:
    return datetime.now(UTC)


def iso(moment: datetime) -> str:
    """A UTC timestamp in ISO format, e.g. "2026-12-04T18:30:05.123456+00:00"."""
    return moment.astimezone(UTC).isoformat()


def normalize_code(raw: str) -> str | None:
    """Tidy a typed invite code ("k7qm2d " -> "K7QM2D"); None if it can't be one."""
    code = raw.strip().upper()
    return code if _CODE_PATTERN.match(code) else None


def new_code() -> str:
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def clean_name(raw: str | None, default: str | None) -> str | None:
    """A display name safe to store and show: no control characters, trimmed."""
    if raw is None:
        return default
    text = "".join(ch for ch in raw if not unicodedata.category(ch).startswith("C"))
    text = " ".join(text.split())[:NAME_MAX_LENGTH]
    return text or default


def clean_position(value: Any) -> float:
    """A playback position: a real, non-negative number of seconds."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise WatchPartyError(422, "position_seconds must be a number of seconds.")
    number = float(value)
    if not math.isfinite(number):
        raise WatchPartyError(422, "position_seconds must be a real number.")
    return max(0.0, number)


def _clamp(position: float, duration: float | None) -> float:
    position = max(0.0, position)
    return min(position, duration) if duration else position


def current_position(room: WatchPartyRoom, duration: float | None, now: datetime) -> float:
    """Where playback is right now: the saved spot, plus time elapsed if playing."""
    position = room.position_seconds
    if room.is_playing:
        position += max(0.0, (now - room.updated_at).total_seconds())
    return _clamp(position, duration)


# ---------------------------------------------------------------------------
# Database work (plain functions; the async code runs them in a thread)
# ---------------------------------------------------------------------------


def _find_room(db: Session, code: str | None, lock: bool = False) -> WatchPartyRoom:
    if code is None:
        raise WatchPartyError(404, ROOM_NOT_FOUND)
    query = select(WatchPartyRoom).where(WatchPartyRoom.room_code == code)
    if lock:
        # "FOR UPDATE": other changes to this room wait until we've saved, so
        # two people pressing play at the same moment can't mix up state_version.
        query = query.with_for_update()
    room = db.scalar(query)
    if room is None:
        raise WatchPartyError(404, ROOM_NOT_FOUND)
    return room


def _forget_old_members(db: Session, room_id: int, keep: set[int]) -> None:
    query = delete(WatchPartyMember).where(
        WatchPartyMember.room_id == room_id,
        WatchPartyMember.last_seen_at < utcnow() - FORGET_MEMBERS_AFTER,
    )
    if keep:
        query = query.where(WatchPartyMember.id.not_in(keep))
    db.execute(query)


def room_state(db: Session, room: WatchPartyRoom, connected: set[int]) -> dict:
    """Everything a client needs to know about a room, ready to send as JSON."""
    now = utcnow()
    media = db.get(MediaItem, room.media_id)
    duration = media.duration_seconds if media else None
    active_since = now - timedelta(seconds=ACTIVE_SECONDS)
    members = db.scalars(
        select(WatchPartyMember).where(WatchPartyMember.room_id == room.id).order_by(WatchPartyMember.id)
    )
    return {
        "room_code": room.room_code,
        "media": {
            "id": room.media_id,
            "title": media.title if media else None,
            "duration_seconds": duration,
            # Lets the hub hold the room back from a viewer whose kids' lock
            # doesn't allow this video (see Connection.may_see).
            "certification": media.certification if media else None,
        },
        "host_label": room.host_label,
        "is_playing": room.is_playing,
        # The spot saved at updated_at...
        "position_seconds": room.position_seconds,
        "updated_at": iso(room.updated_at),
        # ...and where that means playback is at server_timestamp. Players
        # compare this with their own position to decide whether to correct.
        "current_position_seconds": current_position(room, duration, now),
        "server_timestamp": iso(now),
        "state_version": room.state_version,
        "members": [
            {
                "id": m.id,
                "display_name": m.display_name,
                "last_seen_at": iso(m.last_seen_at),
                "connected": m.id in connected,
            }
            for m in members
            if m.id in connected or m.last_seen_at >= active_since
        ],
    }


_rooms_started: dict[int, deque[float]] = {}


def check_room_allowance(user_id: int) -> None:
    """Count one new room for this person; 429 if they've started too many this hour."""
    cutoff = time.monotonic() - 3600
    started = _rooms_started.setdefault(user_id, deque())
    while started and started[0] <= cutoff:
        started.popleft()
    if len(started) >= MAX_ROOMS_PER_HOUR:
        raise WatchPartyError(429, "You've started a lot of watch parties this hour. Reuse one, or wait a while.")
    started.append(time.monotonic())


def _forget_idle_rooms(db: Session, now: datetime) -> None:
    """Delete rooms with no playback change and no one around for FORGET_ROOMS_AFTER.

    Their member lists go with them (the database's ON DELETE CASCADE).
    Someone still connected is "seen" every few seconds, so their room stays.
    """
    cutoff = now - FORGET_ROOMS_AFTER
    recently_seen = select(WatchPartyMember.id).where(
        WatchPartyMember.room_id == WatchPartyRoom.id, WatchPartyMember.last_seen_at >= cutoff
    )
    db.execute(
        delete(WatchPartyRoom)
        .where(WatchPartyRoom.updated_at < cutoff, ~recently_seen.exists())
        .execution_options(synchronize_session=False)
    )


def create_room(
    db: Session, media_id: int, host_label: str | None, display_name: str | None, user_id: int | None = None
) -> tuple[dict, dict]:
    """Make a room (and its first member, owned by user_id). Returns (room state, that member)."""
    media = db.get(MediaItem, media_id)
    if media is None:
        raise WatchPartyError(404, "No video with that id in the catalog.")
    name = clean_name(display_name, "Host")
    label = clean_name(host_label, None) or clean_name(display_name, None)
    now = utcnow()
    _forget_idle_rooms(db, now)
    for _attempt in range(10):
        room = WatchPartyRoom(
            room_code=new_code(),
            media_id=media_id,
            position_seconds=0.0,
            is_playing=False,
            host_label=label,
            state_version=0,
            updated_at=now,
        )
        try:
            with db.begin_nested():  # a "savepoint": undo just this if the code is taken
                db.add(room)
                db.flush()
            break
        except IntegrityError:
            continue  # someone else has this code (very unlikely); pick another
    else:
        raise WatchPartyError(503, "Couldn't find a free room code. Try again.")
    member = WatchPartyMember(room_id=room.id, user_id=user_id, display_name=name, last_seen_at=now)
    db.add(member)
    db.commit()
    return room_state(db, room, set()), {"id": member.id, "display_name": member.display_name}


def get_room_state(db: Session, code: str | None, connected: set[int]) -> dict:
    room = _find_room(db, code)
    _forget_old_members(db, room.id, connected)
    db.commit()
    return room_state(db, room, connected)


def _following_episode(db: Session, current: MediaItem, allowed: list[str] | None = None) -> MediaItem | None:
    """The next episode of this show, in season and episode order.

    The show is grouped the way the page groups it (showGroupKey in
    lib/library.ts), from the episodes the page has: missing files and (for a
    kids' profile, `allowed`) episodes above its level are left out, so the
    episode the page offers is the one accepted here (CodeRabbit). The
    playing episode itself always counts, as the place to count on from."""
    if current.media_type != "episode" or not current.show_title:
        return None

    def visible(row: MediaItem) -> bool:
        if row.id == current.id:
            return True
        if row.missing_since is not None:
            return False
        return allowed is None or (row.certification or "").upper() in allowed

    # Gather every episode that could share the show: its name, its TMDB id,
    # the other names that TMDB show goes by, and the TMDB show its name maps
    # to; repeated until nothing new turns up (a few rounds at most).
    names = {_normalized_title(current.show_title)}
    tmdb_ids = {current.tmdb_id} if current.tmdb_type == "tv" and current.tmdb_id else set()
    rows: dict[int, MediaItem] = {}
    for _round in range(5):
        found = db.scalars(
            select(MediaItem).where(
                MediaItem.media_type == "episode",
                or_(
                    _normalized_column(MediaItem.show_title).in_(names),
                    and_(MediaItem.tmdb_type == "tv", MediaItem.tmdb_id.in_(tmdb_ids)) if tmdb_ids else false(),
                ),
            )
        ).all()
        rows = {row.id: row for row in found if visible(row)}
        matched = [row for row in rows.values() if row.tmdb_type == "tv" and row.tmdb_id]
        new_names = names | {_normalized_title(row.show_title) for row in matched}
        new_ids = tmdb_ids | set(_show_aliases(rows.values()).values()) | {row.tmdb_id for row in matched}
        if new_names == names and new_ids == tmdb_ids:
            break
        names, tmdb_ids = new_names, new_ids
    aliases = _show_aliases(rows.values())
    key = _show_key(current, aliases)
    same_show = [row for row in rows.values() if _show_key(row, aliases) == key]
    ordered = sorted(same_show, key=lambda row: (row.season_number or 0, row.episode_number or 0, row.id))
    for index, row in enumerate(ordered):
        if row.id == current.id and index + 1 < len(ordered):
            return ordered[index + 1]
    return None


def _normalized_title(title: str | None) -> str:
    return " ".join((title or "").lower().split())


def _normalized_column(column):
    """_normalized_title, in SQL."""
    return func.btrim(func.regexp_replace(func.lower(column), r"\s+", " ", "g"))


def _show_aliases(episodes) -> dict[str, int]:
    """Show names that belong to exactly one TMDB show (same rule as the page)."""
    seen: dict[str, set[int]] = {}
    for row in episodes:
        if row.tmdb_type == "tv" and row.tmdb_id:
            seen.setdefault(_normalized_title(row.show_title), set()).add(row.tmdb_id)
    return {name: next(iter(ids)) for name, ids in seen.items() if len(ids) == 1}


def _show_key(row: MediaItem, aliases: dict[str, int]) -> str:
    """Same as showGroupKey in frontend/src/lib/library.ts."""
    if row.tmdb_type == "tv" and row.tmdb_id:
        return f"tmdb:{row.tmdb_id}"
    name = _normalized_title(row.show_title)
    return f"tmdb:{aliases[name]}" if name in aliases else f"name:{name}"


def _check_everyone_may_view(db: Session, room: WatchPartyRoom, connected: set[int], item: MediaItem) -> None:
    """Refuse a new video that someone watching in the room may not see.

    The episode plays on every connected viewer's screen, so the kids' lock of
    each of them applies, not only that of whoever chose it."""
    if not connected:
        return
    user_ids = set(
        db.scalars(
            select(WatchPartyMember.user_id).where(
                WatchPartyMember.room_id == room.id,
                WatchPartyMember.id.in_(connected),
                WatchPartyMember.user_id.is_not(None),
            )
        )
    )
    if not user_ids:
        return
    for viewer in db.scalars(select(User).where(User.id.in_(user_ids), User.is_kid.is_(True))):
        if not auth.may_view(auth.snapshot(viewer), item.certification):
            raise WatchPartyError(403, "Someone in this party can't watch that episode on their profile.")


def apply_event(
    db: Session,
    code: str | None,
    event_type: str,
    position: float | None,
    is_playing: bool | None,
    member_id: int | None,
    connected: set[int],
    media_id: int | None = None,
    allowed: list[str] | None = None,
) -> tuple[dict, bool]:
    """Apply a playback event. Returns (room state, whether the state changed).

    media_id: for "media", the next episode to switch to. For the other
    events, the episode the control was meant for (optional): if the room has
    moved on to another episode meanwhile, it's refused (409) instead of
    moving the new episode (CodeRabbit). allowed: the sender's kids' lock
    (allowed certifications, None = everything), checked against the room's
    video as it is now, under the room's lock.

    play:      starts playing (from position_seconds, or from where it is).
    pause:     pauses (at position_seconds, or where it is).
    seek:      jumps to position_seconds; keeps playing/paused unless
               is_playing says otherwise.
    heartbeat: "I'm still here". Changes nothing; the answer lets the sender
               check it's in step. (So that players don't fight over the
               position, only real actions move it.)
    """
    if event_type not in EVENT_TYPES:
        raise WatchPartyError(422, f"event_type must be one of: {', '.join(EVENT_TYPES)}.")
    if event_type == "seek" and position is None:
        raise WatchPartyError(422, "A seek needs position_seconds.")
    room = _find_room(db, code, lock=event_type != "heartbeat")
    now = utcnow()
    if allowed is not None:
        playing = db.get(MediaItem, room.media_id)
        if playing is None or (playing.certification or "").upper() not in allowed:
            db.rollback()
            raise WatchPartyError(404, ROOM_NOT_FOUND)
    # Heartbeats always get a sync, whatever episode they name.
    if event_type not in ("media", "heartbeat") and media_id is not None and media_id != room.media_id:
        db.rollback()
        raise WatchPartyError(409, EPISODE_CHANGED)
    if member_id is not None:
        _touch(db, room.id, member_id, now)
    if event_type == "heartbeat":
        db.commit()
        return room_state(db, room, connected), False

    if event_type == "media":
        current = db.get(MediaItem, room.media_id)
        nxt = _following_episode(db, current, allowed) if current is not None else None
        if nxt is None or nxt.id != media_id:
            raise WatchPartyError(422, "That isn't the next episode of this show.")
        _check_everyone_may_view(db, room, connected, nxt)
        room.media_id = nxt.id
        room.position_seconds = 0.0
        room.is_playing = True
        room.updated_at = now
        room.state_version += 1
        db.commit()
        return room_state(db, room, connected), True

    media = db.get(MediaItem, room.media_id)
    duration = media.duration_seconds if media else None
    target = _clamp(position, duration) if position is not None else current_position(room, duration, now)
    room.position_seconds = target
    if event_type == "play":
        room.is_playing = True
    elif event_type == "pause":
        room.is_playing = False
    elif is_playing is not None:
        room.is_playing = is_playing
    room.updated_at = now
    room.state_version += 1
    db.commit()
    return room_state(db, room, connected), True


def _touch(db: Session, room_id: int, member_id: int, now: datetime) -> None:
    member = db.get(WatchPartyMember, member_id)
    if member is not None and member.room_id == room_id:
        member.last_seen_at = now


def touch_member(db: Session, room_code: str, member_id: int) -> None:
    room = db.scalar(select(WatchPartyRoom.id).where(WatchPartyRoom.room_code == room_code))
    if room is not None:
        _touch(db, room, member_id, utcnow())
        db.commit()


def join_room(
    db: Session,
    code: str | None,
    display_name: str | None,
    member_id: int | None,
    connected: set[int],
    user_id: int | None = None,
) -> dict:
    """Add someone to a room (or welcome back an existing member). Returns the member.

    An existing member id is only reused if no open connection is using it,
    and only by the person it belongs to (user_id), so nobody can take over
    someone else's place in the room. Otherwise (say, the same link open in
    two tabs) the newcomer gets their own member: two connections sharing one
    would delete it when the first one left, removing the other,
    still-connected one from the room.
    """
    room = _find_room(db, code)
    now = utcnow()
    member = db.get(WatchPartyMember, member_id) if member_id and member_id not in connected else None
    if member is None or member.room_id != room.id or member.user_id != user_id:
        member = WatchPartyMember(
            room_id=room.id, user_id=user_id, display_name=clean_name(display_name, "Guest"), last_seen_at=now
        )
        db.add(member)
    else:
        member.last_seen_at = now
        member.display_name = clean_name(display_name, member.display_name)
    db.commit()
    return {"id": member.id, "display_name": member.display_name}


def own_member(db: Session, code: str | None, member_id: int, user_id: int) -> int | None:
    """member_id if it's this person's own member of this room, else None.

    A playback change sent over HTTP names its member id in the request, so
    it's checked here: nobody can act in someone else's name (the id is used
    to tell who made a change, and for each player's echo guard).
    """
    member = db.get(WatchPartyMember, member_id)
    if member is None or member.user_id != user_id:
        return None
    room = db.scalar(select(WatchPartyRoom.id).where(WatchPartyRoom.room_code == code))
    return member_id if room is not None and member.room_id == room else None


def leave_room(db: Session, member_id: int) -> None:
    db.execute(delete(WatchPartyMember).where(WatchPartyMember.id == member_id))
    db.commit()


def _in_session(work, *args):
    """Run one piece of database work in its own short session."""
    with SessionLocal() as db:
        return work(db, *args)


def _current_allowed(db: Session, user_id: int) -> list[str] | None:
    """This account's kids' lock as it is now (nothing allowed if it's gone)."""
    user = db.get(User, user_id)
    return [] if user is None else auth.allowed_certifications(auth.snapshot(user))


async def run_db(work, *args):
    """Run database work in a worker thread, so the server keeps answering meanwhile."""
    return await anyio.to_thread.run_sync(_in_session, work, *args)


# ---------------------------------------------------------------------------
# Live connections: who is in which room, and sending to them
# ---------------------------------------------------------------------------


@dataclass(eq=False)
class Connection:
    """One open WebSocket in a room."""

    websocket: WebSocket
    member_id: int
    display_name: str
    client_id: str | None = None
    # This viewer's kids' lock: allowed certifications, None = everything.
    allowed: list[str] | None = None
    # Whose connection this is, to read their kids' lock again (it can change
    # while they're connected).
    user_id: int | None = None
    last_seen_written: float = field(default_factory=time.monotonic)
    recent_messages: deque = field(default_factory=deque)
    # Only one message is written to a connection at a time (a broadcast and
    # a direct reply could otherwise overlap).
    send_lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    # The newest room state_version sent to this viewer (snapshot included).
    delivered_version: int = -1

    def may_see(self, message: dict) -> bool:
        """Whether this viewer may receive a message about the room's video.

        Every message carrying the room is checked for each viewer, so a kid
        is never sent the title of an episode above their level, even if the
        party switched to it at the moment they joined (CodeRabbit)."""
        if self.allowed is None:
            return True
        media = (message.get("room") or {}).get("media") or {}
        if not media:
            return True
        return (media.get("certification") or "").upper() in self.allowed


class RoomHub:
    """Keeps track of the open connections in each room and sends to them."""

    def __init__(self) -> None:
        self._rooms: dict[str, set[Connection]] = {}
        # One lock per room for joining and leaving (see membership).
        self._membership_locks: dict[str, tuple[asyncio.Lock, list[int]]] = {}

    @contextlib.asynccontextmanager
    async def membership(self, code: str):
        """Joining and leaving a room take turns.

        Without this, a quick reconnect with the same member_id (React's
        development mode reconnects on every page load) could go: old
        connection leaves the hub -> new connection reuses its member (no open
        connection holds it any more) -> old connection's clean-up deletes that
        member. The viewer then vanished from everyone's member list (seen in
        the browser tests, about 1 run in 10). Each lock is dropped when nobody
        is waiting for it, so finished rooms leave nothing behind.
        """
        lock, users = self._membership_locks.setdefault(code, (asyncio.Lock(), [0]))
        users[0] += 1
        try:
            async with lock:
                yield
        finally:
            users[0] -= 1
            if users[0] == 0:
                del self._membership_locks[code]

    def join(self, code: str, connection: Connection) -> None:
        self._rooms.setdefault(code, set()).add(connection)

    def leave(self, code: str, connection: Connection) -> bool:
        """Remove a connection. Returns False if it was already gone."""
        connections = self._rooms.get(code)
        if not connections or connection not in connections:
            return False
        connections.discard(connection)
        if not connections:
            del self._rooms[code]
        return True

    def connected_member_ids(self, code: str | None) -> set[int]:
        return {c.member_id for c in self._rooms.get(code or "", ())}

    def connection_count(self, code: str) -> int:
        return len(self._rooms.get(code, ()))

    async def send(self, code: str, connection: Connection, message: dict) -> bool:
        """Send to one connection. If it fails or takes too long, drop the connection.

        A room state older than one this viewer already has is dropped (it was
        overtaken while waiting to be sent). A viewer whose kids' lock doesn't
        allow the room's video as it is now gets the same "no such party"
        answer as at the door, and is let go; an obsolete state never does
        that (CodeRabbit)."""
        version = (message.get("room") or {}).get("state_version")
        forbidden = False
        try:
            with anyio.fail_after(SEND_TIMEOUT_SECONDS):
                async with connection.send_lock:
                    if isinstance(version, int):
                        if version < connection.delivered_version:
                            return True
                        forbidden = not connection.may_see(message)
                        if forbidden and connection.user_id is not None:
                            # The episode was approved with every viewer's
                            # current level: read this viewer's again before
                            # letting them go, in case it was raised since
                            # they connected (CodeRabbit).
                            connection.allowed = await run_db(_current_allowed, connection.user_id)
                            forbidden = not connection.may_see(message)
                        if not forbidden:
                            connection.delivered_version = version
                    if not forbidden:
                        await connection.websocket.send_json(message)
                        return True
                    self.leave(code, connection)
                    await connection.websocket.send_json({"type": "error", "detail": ROOM_NOT_FOUND})
                    await connection.websocket.close(code=CLOSE_ROOM_NOT_FOUND, reason=ROOM_NOT_FOUND)
                    return False
        except Exception:  # gone, broken, or too slow: all handled the same way
            if self.leave(code, connection):
                logger.info("Watch party %s: dropped an unresponsive connection", code)
            with anyio.move_on_after(1, shield=True), contextlib.suppress(Exception):
                await connection.websocket.close()
            return False

    async def broadcast(self, code: str, message: dict, exclude: Connection | None = None) -> None:
        """Send to everyone in the room (except `exclude`), all at once.

        Sending in parallel means one slow viewer doesn't delay the others;
        each send has its own time limit (see send).
        """
        targets = [c for c in self._rooms.get(code, ()) if c is not exclude]
        if targets:
            await asyncio.gather(*(self.send(code, c, message) for c in targets))


hub = RoomHub()


# ---------------------------------------------------------------------------
# The WebSocket conversation
# ---------------------------------------------------------------------------


def _within_rate_limit(connection: Connection) -> bool:
    now = time.monotonic()
    recent = connection.recent_messages
    while recent and now - recent[0] > RATE_WINDOW_SECONDS:
        recent.popleft()
    if len(recent) >= RATE_LIMIT_MESSAGES:
        return False
    recent.append(now)
    return True


def _read_event(text: str) -> tuple[str, float | None, bool | None, str | None, int | None]:
    """Check a client message. Returns (event_type, position, is_playing, client_id, media_id)."""
    if len(text) > MAX_MESSAGE_CHARS:
        raise WatchPartyError(413, "Message too large.")
    try:
        data = json.loads(text)
    except ValueError as error:
        raise WatchPartyError(400, 'Messages must be JSON, e.g. {"type": "play", "position_seconds": 12.5}.') from error
    if not isinstance(data, dict):
        raise WatchPartyError(400, "Messages must be JSON objects.")
    event_type = data.get("type", data.get("event_type"))
    if event_type not in EVENT_TYPES:
        raise WatchPartyError(422, f'"type" must be one of: {", ".join(EVENT_TYPES)}.')
    position = data.get("position_seconds")
    position = None if position is None else clean_position(position)
    is_playing = data.get("is_playing")
    if is_playing is not None and not isinstance(is_playing, bool):
        raise WatchPartyError(422, "is_playing must be true or false.")
    client_id = data.get("client_id")
    client_id = client_id[:64] if isinstance(client_id, str) else None
    media_id = data.get("media_id")
    if event_type == "media" and (type(media_id) is not int or media_id < 1):
        raise WatchPartyError(422, "Choosing the next episode needs its id.")
    if media_id is not None and (type(media_id) is not int or media_id < 1):
        raise WatchPartyError(422, "media_id must be a video id.")
    return event_type, position, is_playing, client_id, media_id


async def handle_websocket(
    websocket: WebSocket,
    room_code: str,
    display_name: str | None,
    member_id: int | None,
    client_id: str | None,
    user_id: int | None = None,
    allowed: list[str] | None = None,
) -> None:
    """Look after one viewer's live connection, from joining until leaving.

    Messages the server sends (all JSON, all with "type"):
      snapshot       right after connecting: the room, and who "you" are
      state          someone else played, paused or seeked (with the new room state)
      ack            your own change was saved (with the new room state)
      sync           answer to your heartbeat (the room state, to check you're in step)
      member_joined / member_left
      error          something was wrong with your last message (connection stays open)

    Messages a client sends: {"type": "play" | "pause" | "seek" | "heartbeat" | "media",
    "position_seconds": 12.5, "is_playing": true (optional), "client_id": "..." (optional),
    "media_id": 42 (for "media": the next episode of the show; for the others,
    optional: the episode the control is for, refused if the party has moved on)}
    """
    code = normalize_code(room_code)
    await websocket.accept()
    # Choosing the member and joining the hub happen in one turn (see
    # RoomHub.membership), so no clean-up can delete the member in between.
    refused: WatchPartyError | None = None
    async with hub.membership(code or ""):
        try:
            member = await run_db(join_room, code, display_name, member_id, hub.connected_member_ids(code), user_id)
        except WatchPartyError as error:
            refused = error
        else:
            connection = Connection(
                websocket, member["id"], member["display_name"], (client_id or "")[:64] or None, allowed, user_id
            )
            hub.join(code, connection)
    if refused is not None:
        # Accept-then-close, so the client gets a readable reason and a clear
        # close code instead of an anonymous refused connection. (Outside the
        # lock: a slow client mustn't hold up others joining or leaving.)
        with contextlib.suppress(Exception):
            await websocket.send_json({"type": "error", "detail": refused.message})
            await websocket.close(code=CLOSE_ROOM_NOT_FOUND, reason=refused.message)
        return
    logger.info("Watch party %s: %s joined (%d connected)", code, member["display_name"], hub.connection_count(code))
    try:
        # The snapshot must be the first thing this viewer receives. Holding
        # this connection's send lock while it's prepared makes any broadcast
        # that happens meanwhile wait, and arrive after it (with a state_version
        # the player can compare). Joining the hub before taking the snapshot
        # means no change can be missed in between.
        async with connection.send_lock:
            state = await run_db(get_room_state, code, hub.connected_member_ids(code))
            if not connection.may_see({"room": state}):
                # The party switched to an episode above this viewer's level
                # between the door check and now.
                with contextlib.suppress(Exception):
                    await websocket.send_json({"type": "error", "detail": ROOM_NOT_FOUND})
                    await websocket.close(code=CLOSE_ROOM_NOT_FOUND, reason=ROOM_NOT_FOUND)
                return
            connection.delivered_version = state["state_version"]
            try:
                with anyio.fail_after(SEND_TIMEOUT_SECONDS):
                    await websocket.send_json({"type": "snapshot", "you": member, "room": state})
            except Exception:
                return  # gone already (or too slow); tidied up below
        await hub.broadcast(code, {"type": "member_joined", "member": member, "room": state}, exclude=connection)
        await _conversation(code, connection)
    except WebSocketDisconnect:
        pass  # they left; tidied up below
    except Exception:
        # Anything unexpected ends only this viewer's connection, never the
        # backend; the details go to the log.
        logger.exception("Watch party %s: connection of %s failed", code, member["display_name"])
    finally:
        # Shielded: this clean-up must finish even if the server is stopping
        # or the connection was cancelled mid-way.
        with anyio.CancelScope(shield=True):
            # Out of the hub at once (not shown as connected while waiting).
            hub.leave(code, connection)
            try:
                removed = False
                async with hub.membership(code):
                    # A reconnect may have taken this member over meanwhile
                    # (or after the hub dropped this connection): keep it then,
                    # and don't tell the others they left.
                    if connection.member_id not in hub.connected_member_ids(code):
                        await run_db(leave_room, connection.member_id)
                        removed = True
                if removed and hub.connection_count(code):
                    state = await run_db(get_room_state, code, hub.connected_member_ids(code))
                    await hub.broadcast(code, {"type": "member_left", "member": member, "room": state})
            except WatchPartyError:
                pass  # the room itself was deleted meanwhile (its video left the catalog)
            except Exception:
                logger.exception("Watch party %s: problem while tidying up after %s", code, member["display_name"])
            logger.info("Watch party %s: %s left", code, member["display_name"])


async def _conversation(code: str, connection: Connection) -> None:
    """Read messages from one viewer until they disconnect."""
    websocket = connection.websocket
    while True:
        message = await websocket.receive()
        if message["type"] == "websocket.disconnect":
            return
        text = message.get("text")
        try:
            if text is None:
                raise WatchPartyError(400, "Send text messages (JSON), not binary data.")
            if not _within_rate_limit(connection):
                raise WatchPartyError(429, "Too many messages; slow down (send seeks when dragging stops).")
            event_type, position, is_playing, client_id, media_id = _read_event(text)
            if connection.user_id is not None:
                # The kids' lock as it is now, not as it was when they joined:
                # an adult may have lowered it since (CodeRabbit). Heartbeats
                # come here too, so deliveries use a level at most one
                # heartbeat old.
                connection.allowed = await run_db(_current_allowed, connection.user_id)
            state, changed = await run_db(
                apply_event,
                code,
                event_type,
                position,
                is_playing,
                None,
                hub.connected_member_ids(code),
                media_id,
                connection.allowed,
            )
        except WatchPartyError as error:
            if error.status_code == 404:  # the room was deleted while they were in it
                await hub.send(code, connection, {"type": "error", "detail": error.message})
                with contextlib.suppress(Exception):
                    await websocket.close(code=CLOSE_ROOM_NOT_FOUND, reason=error.message)
                return
            await hub.send(code, connection, {"type": "error", "detail": error.message})
            continue
        except Exception:
            # Never let one bad moment (say, the database restarting) end the
            # backend or the connection; log it and tell the viewer.
            logger.exception("Watch party %s: couldn't handle a message", code)
            await hub.send(
                code, connection, {"type": "error", "detail": "The server couldn't save that change. Try again."}
            )
            continue

        await _note_seen(code, connection)
        if not changed:
            await hub.send(code, connection, {"type": "sync", "room": state})
            continue
        details = {
            "event_type": event_type,
            "source_member_id": connection.member_id,
            "client_id": client_id or connection.client_id,
            "room": state,
        }
        await hub.send(code, connection, {"type": "ack", **details})
        await hub.broadcast(code, {"type": "state", **details}, exclude=connection)


async def _note_seen(code: str, connection: Connection) -> None:
    """Record that this viewer is still here (in the database at most every 15 s)."""
    now = time.monotonic()
    if now - connection.last_seen_written >= LAST_SEEN_WRITE_SECONDS:
        connection.last_seen_written = now
        await run_db(touch_member, code, connection.member_id)
