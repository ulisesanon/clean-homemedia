"""Live TV: channels from an M3U playlist, a programme guide from XMLTV.

How it fits together:

1. M3U playlist. A plain text list of channels, used by most IPTV services.
   An administrator adds it on the Live TV page, as a link or an uploaded
   file (stored in the live_tv_playlist table); otherwise LIVE_TV_M3U_URL
   from the .env file is used. Each channel is two lines:

       #EXTINF:-1 tvg-id="news.one" tvg-logo="http://.../logo.png" group-title="News",News One
       http://provider.example/live/news-one.ts

   The first line describes the channel (its guide id, logo, group, and
   name after the comma); the second is where its live video comes from.

2. XMLTV guide (LIVE_TV_XMLTV_URL). An XML file listing programmes:

       <programme channel="news.one" start="20261203180000 +0000" stop="...">
         <title>Evening News</title><desc>...</desc>
       </programme>

   Guide matching: a programme belongs to the channel whose tvg-id equals the
   programme's channel="..." (or, if the playlist has no tvg-id for it, whose
   name matches one of the guide's <display-name>s for that id). All times are
   converted to UTC before being stored.

3. Refresh (POST /api/livetv/refresh, and automatically every
   GUIDE_REFRESH_SECONDS). Both files are read and saved into the database.
   Refreshing again updates the same rows instead of adding copies.

4. Playing (GET /api/livetv/stream/{id}). The browser asks the backend, and
   the backend relays the channel's stream (see open_stream for why and how
   this is done safely).

Every problem (feed not set, unreachable, malformed) becomes a clear warning
in the refresh summary instead of a crash.
"""

import base64
import contextlib
import hashlib
import io
import ipaddress
import logging
import os
import pyexpat
import re
import secrets
import socket
import threading
import time
import xml.etree.ElementTree as ET
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

import anyio
import defusedxml.ElementTree as DefusedET  # hardened XML parsing for untrusted input
import httpx
from sqlalchemy import delete, func, insert, select
from sqlalchemy.orm import Session

from app.models import LiveChannel, LiveTvPlaylist, ProgramGuideEntry

logger = logging.getLogger("uvicorn.error")

# Settings (from docker-compose.yml). Empty means "not configured".
LIVE_TV_M3U_URL = os.environ.get("LIVE_TV_M3U_URL", "").strip()
LIVE_TV_XMLTV_URL = os.environ.get("LIVE_TV_XMLTV_URL", "").strip()


def _refresh_seconds() -> int:
    """GUIDE_REFRESH_SECONDS, at least 60; a typo falls back to 3600 instead of stopping the backend."""
    value = os.environ.get("GUIDE_REFRESH_SECONDS", "").strip()
    try:
        return max(60, int(value)) if value else 3600
    except ValueError:
        logger.warning("GUIDE_REFRESH_SECONDS=%r isn't a whole number; using 3600", value)
        return 3600


GUIDE_REFRESH_SECONDS = _refresh_seconds()

# Local files may only be read from these folders (inside the container).
ALLOWED_LOCAL_DIRS = [
    Path(p.strip()) for p in os.environ.get("LIVE_TV_LOCAL_DIRS", "/livetv,/media").split(",") if p.strip()
] or [Path("/livetv")]

# Waiting limits for web requests: up to 5 s to connect, and up to 15 s
# without receiving any data before giving up.
TIMEOUTS = httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)
# Live video relays: providers often pause briefly between segments or during
# ads. A 15 s read gap was ending streams that were still on air.
STREAM_TIMEOUTS = httpx.Timeout(connect=5.0, read=60.0, write=10.0, pool=5.0)

# The read limit above is per piece of data, so a server sending a trickle
# could otherwise keep a download going for ever. These cap the whole thing.
FEED_DEADLINE_SECONDS = 120  # downloading a playlist or guide
PLAYLIST_DEADLINE_SECONDS = 15  # fetching one HLS playlist for the player
# Biggest playlist/guide file accepted (guides for many channels can be large).
MAX_FEED_BYTES = 200 * 1024 * 1024
# Biggest playlist file accepted from the Live TV page (an upload is kept in
# the database so the automatic refresh can read it again).
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
# Biggest HLS playlist relayed (they're small text files).
MAX_PLAYLIST_BYTES = 2 * 1024 * 1024
# Live video is relayed in pieces of this size.
STREAM_CHUNK_BYTES = 64 * 1024
# Guide entries that ended longer ago than this are deleted at each refresh.
KEEP_ENDED_PROGRAMMES = timedelta(hours=12)

UNTITLED = "Untitled Programme"

# Python reads XML with the Expat library. Versions before 2.7.2 have known
# weaknesses against booby-trapped XML (Python's own security notes), so warn
# if the system's copy is older (Fedora updates it with `dnf upgrade`).
_EXPAT = tuple(int(n) for n in re.findall(r"\d+", pyexpat.EXPAT_VERSION)[:3])
if _EXPAT < (2, 7, 2):
    logger.warning("%s is older than 2.7.2; update it before using guides you don't trust", pyexpat.EXPAT_VERSION)


class FeedError(Exception):
    """A playlist or guide couldn't be loaded (the message says why)."""


class LiveTvError(Exception):
    """A problem to report to the web page, with the HTTP status to use."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


# ---------------------------------------------------------------------------
# Small helpers
# ---------------------------------------------------------------------------


def redact(location: str) -> str:
    """An address safe to show and log: without user name, password, ?query or inner folders.

    IPTV addresses often carry the account's credentials, in the query
    (http://host/get.php?username=...&password=...) or in the path
    (http://host/live/USER/PASS/list.m3u), and messages end up on the web
    page and in the logs. So only the host and the file name are kept:
    http://host/…/list.m3u (path credentials found by a CodeRabbit review).
    """
    parts = urlsplit(location)
    if not parts.scheme or parts.scheme == "file":
        return location
    host = parts.hostname or ""
    try:
        if parts.port:
            host += f":{parts.port}"
    except ValueError:
        pass  # a malformed port number: leave it out
    segments = parts.path.split("/")
    path = parts.path if len(segments) <= 2 else f"/…/{segments[-1]}"
    return urlunsplit((parts.scheme, host, path, "…" if parts.query else "", ""))


def _clean(value: str | None, limit: int) -> str | None:
    """Trim text to fit its database column; PostgreSQL also refuses NUL characters."""
    if value is None:
        return None
    value = value.replace("\x00", "").strip()[:limit]
    return value or None


# ---------------------------------------------------------------------------
# Loading a playlist or guide (from the web, file:// or a local file)
# ---------------------------------------------------------------------------


def _local_path(location: str) -> Path:
    """Turn a file:// address or plain path into a safe, real local path.

    resolve() follows ".." and shortcuts to the real location, which must be
    inside one of ALLOWED_LOCAL_DIRS, so a playlist setting can't be used to
    read other files on the server.
    """
    raw = unquote(urlsplit(location).path) if location.startswith("file://") else location
    path = Path(raw)
    if not path.is_absolute():
        path = ALLOWED_LOCAL_DIRS[0] / path  # a bare name means "in /livetv"
    real = path.resolve()
    if not any(real.is_relative_to(allowed.resolve()) for allowed in ALLOWED_LOCAL_DIRS):
        allowed = ", ".join(str(d) for d in ALLOWED_LOCAL_DIRS)
        raise FeedError(f"{location}: local files must be inside {allowed}")
    if not real.is_file():
        raise FeedError(f"{location}: file not found")
    if real.stat().st_size > MAX_FEED_BYTES:
        raise FeedError(f"{location}: file is larger than {MAX_FEED_BYTES // (1024 * 1024)} MB")
    return real


def load_feed(location: str) -> bytes:
    """Read a playlist or guide from a web address or a local file."""
    scheme = urlsplit(location).scheme.lower()
    if scheme in ("http", "https"):
        shown = redact(location)
        deadline = time.monotonic() + FEED_DEADLINE_SECONDS
        try:
            with (
                httpx.Client(timeout=TIMEOUTS, follow_redirects=True, max_redirects=5) as client,
                client.stream("GET", location) as response,
            ):
                if response.status_code >= 400:
                    raise FeedError(f"{shown}: the server answered HTTP {response.status_code}")
                data = bytearray()
                for chunk in response.iter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_FEED_BYTES:
                        raise FeedError(f"{shown}: larger than {MAX_FEED_BYTES // (1024 * 1024)} MB")
                    if time.monotonic() > deadline:
                        raise FeedError(f"{shown}: took longer than {FEED_DEADLINE_SECONDS} s to download")
                return bytes(data)
        except httpx.TimeoutException as error:
            raise FeedError(f"{shown}: timed out") from error
        except httpx.HTTPError as error:
            raise FeedError(f"{shown}: couldn't connect ({type(error).__name__})") from error
    if scheme in ("", "file"):
        try:
            return _local_path(location).read_bytes()
        except OSError as error:
            raise FeedError(f"{location}: couldn't read the file ({error.strerror})") from error
    raise FeedError(f"{redact(location)}: unsupported address (use http, https, file:// or a path)")


async def _download_checked(location: str) -> bytes:
    """Download a playlist whose address was typed on the Live TV page.

    Unlike LIVE_TV_M3U_URL (which only the server's owner can set), this
    address comes from the web page, so it gets the relay's protection: every
    hop, redirects included, must be on the public internet, unless its host
    is listed in LIVE_TV_TRUSTED_HOSTS. That stops the page being used to make
    the server fetch addresses on your home network or the server itself.
    """
    shown = redact(location)
    client = httpx.AsyncClient(timeout=TIMEOUTS, follow_redirects=False)
    try:
        with anyio.fail_after(FEED_DEADLINE_SECONDS):
            response, _final = await _send_relayed(client, location, {}, None, refuse_downgrade=True)
            try:
                if response.status_code >= 400:
                    raise FeedError(f"{shown}: the server answered HTTP {response.status_code}")
                data = bytearray()
                async for chunk in response.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > MAX_FEED_BYTES:
                        raise FeedError(f"{shown}: larger than {MAX_FEED_BYTES // (1024 * 1024)} MB")
                return bytes(data)
            finally:
                await response.aclose()
    except TimeoutError as error:
        raise FeedError(f"{shown}: took longer than {FEED_DEADLINE_SECONDS} s to download") from error
    except LiveTvError as error:
        if error.status_code == 403:
            raise FeedError(
                f"{shown}: points at a private network address, which isn't allowed for a playlist added on "
                "the page (list the host in LIVE_TV_TRUSTED_HOSTS if it's a device you trust)"
            ) from error
        raise FeedError(f"{shown}: {error.message}") from error
    except httpx.TimeoutException as error:
        raise FeedError(f"{shown}: timed out") from error
    except httpx.HTTPError as error:
        raise FeedError(f"{shown}: couldn't connect ({type(error).__name__})") from error
    finally:
        with anyio.CancelScope(shield=True):
            await client.aclose()


def load_checked_feed(location: str) -> bytes:
    """_download_checked for the synchronous refresh code (runs in a worker thread)."""
    if urlsplit(location).scheme.lower() not in ("http", "https"):
        raise FeedError(f"{redact(location)}: only http and https links can be added on the page")
    return anyio.run(_download_checked, location)


def _as_text(data: bytes) -> str:
    """Decode a feed, tolerating a byte-order mark and stray bad bytes."""
    return data.decode("utf-8-sig", errors="replace")


_BASE64_BODY = re.compile(r"^[A-Za-z0-9+/_-]+={0,2}$")


def unwrap_base64_m3u(text: str) -> tuple[str, list[str]]:
    """If the playlist file is Base64-wrapped M3U, unwrap it once.

    Some lists are stored as one Base64 blob instead of plain ``#EXTM3U`` text.
    This only decodes encoding (Base64) — it is not a password unlocker. Nested
    or encrypted wrappers are left alone.
    """
    stripped = text.strip().lstrip("\ufeff")
    if not stripped or stripped.startswith("#EXT"):
        return text, []

    compact = re.sub(r"\s+", "", stripped)
    if len(compact) < 32 or not _BASE64_BODY.fullmatch(compact):
        return text, []

    padded = compact + ("=" * (-len(compact) % 4))
    raw: bytes | None = None
    for decoder in (base64.b64decode, base64.urlsafe_b64decode):
        try:
            raw = decoder(padded, validate=False)
            break
        except Exception:
            continue
    if raw is None:
        return text, []

    try:
        decoded = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return text, []

    body = decoded.strip().lstrip("\ufeff")
    if not (body.startswith("#EXTM3U") or body.startswith("#EXTINF")):
        return text, []
    return decoded, ["playlist was Base64-encoded; decoded it"]


# ---------------------------------------------------------------------------
# M3U playlist parsing
# ---------------------------------------------------------------------------

_ATTRIBUTE = re.compile(r'([A-Za-z][\w-]*)\s*=\s*"([^"]*)"')


@dataclass
class ParsedChannel:
    name: str
    stream_url: str
    tvg_id: str | None = None
    group_title: str | None = None
    logo_url: str | None = None
    channel_number: int | None = None

    @property
    def identity(self) -> str:
        """What makes this channel "the same channel" at the next refresh.

        The guide id plus the name (or the group plus the name without a guide
        id). Not the guide id alone: providers often give the HD, SD and backup
        versions of a channel the same tvg-id, and keying on it dropped all but
        one (a known bug in other media servers). Not the stream address:
        many providers put a token in it that changes, which would make every
        refresh look like a new channel.
        """
        return "\x1f".join([(self.tvg_id or "").casefold(), (self.group_title or "").casefold(), self.name.casefold()])


def _attribute_part(extinf: str) -> tuple[str, str]:
    """Split '#EXTINF:-1 key="v, w" ...,Name' into (attributes, name).

    The name starts after the first comma that isn't inside quotes (a value
    like group-title="News, Sport" contains commas).
    """
    in_quotes = False
    for index, char in enumerate(extinf):
        if char == '"':
            in_quotes = not in_quotes
        elif char == "," and not in_quotes:
            return extinf[:index], extinf[index + 1 :].strip()
    return extinf, ""


def parse_m3u(text: str) -> tuple[list[ParsedChannel], list[str]]:
    """Read channels from M3U text. Returns (channels, warnings)."""
    lines = [line.strip() for line in text.splitlines()]
    warnings: list[str] = []
    if not lines or not lines[0].startswith("#EXTM3U"):
        warnings.append("playlist doesn't start with #EXTM3U; reading it anyway")

    channels: list[ParsedChannel] = []
    pending: dict | None = None  # details from the last #EXTINF line
    for number, line in enumerate(lines, start=1):
        if not line:
            continue
        if line.startswith("#EXTINF"):
            attributes, name = _attribute_part(line)
            values = {key.lower(): value.strip() for key, value in _ATTRIBUTE.findall(attributes)}
            chno = values.get("tvg-chno", "")
            pending = {
                "name": _clean(name or values.get("tvg-name"), 255),
                "tvg_id": _clean(values.get("tvg-id"), 255),
                "group_title": _clean(values.get("group-title"), 255),
                "logo_url": _clean(values.get("tvg-logo"), 2000),
                # Channel numbers above what the database column holds are ignored.
                "channel_number": int(chno) if chno.isdigit() and int(chno) < 2**31 else None,
            }
        elif line.startswith("#"):
            continue  # other tags (#EXTGRP, #EXTVLCOPT, ...) aren't needed
        elif pending is None:
            warnings.append(f"line {number}: stream address without a #EXTINF line before it; skipped")
        else:
            # No name: show the address shortened (it may carry the login), never in full.
            name = pending.pop("name") or _clean(redact(line), 255) or "Unnamed channel"
            channels.append(ParsedChannel(name=name, stream_url=line.replace("\x00", ""), **pending))
            pending = None
    if not channels:
        warnings.append("no channels found in the playlist")
    return channels, warnings


# ---------------------------------------------------------------------------
# XMLTV guide parsing
# ---------------------------------------------------------------------------

# XMLTV times look like "20261203183000 +0100": year, month, day, then
# optionally hour, minute, second, then optionally a time-zone offset.
_XMLTV_TIME = re.compile(
    r"^(\d{4})(\d{2})(\d{2})(\d{2})?(\d{2})?(\d{2})?(?:\.\d+)?\s*([+-]\d{2}:?\d{2}|Z|[A-Za-z]{3,4})?$"
)


def parse_xmltv_time(value: str | None) -> datetime | None:
    """Turn an XMLTV time into a UTC datetime (None if it can't be read).

    Without a time zone, the time is taken as UTC (what the XMLTV format says).
    """
    if not value:
        return None
    match = _XMLTV_TIME.match(value.strip())
    if not match:
        return None
    year, month, day, hour, minute, second, zone = match.groups()
    try:
        moment = datetime(
            int(year), int(month), int(day), int(hour or 0), int(minute or 0), int(second or 0), tzinfo=UTC
        )
    except ValueError:
        return None
    if zone and zone[0] in "+-":
        digits = zone[1:].replace(":", "")
        offset = timedelta(hours=int(digits[:2]), minutes=int(digits[2:]))
        moment -= offset if zone[0] == "+" else -offset
    return moment


@dataclass
class ParsedProgramme:
    channel: str
    title: str
    start: datetime
    end: datetime
    description: str | None = None


@dataclass
class ParsedGuide:
    programmes: list[ParsedProgramme] = field(default_factory=list)
    # The guide's channel ids, with their display names (for name matching).
    display_names: dict[str, list[str]] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _first_text(element: ET.Element, tag: str, limit: int) -> str | None:
    child = element.find(tag)
    return _clean(child.text, limit) if child is not None else None


def parse_xmltv(data: bytes) -> ParsedGuide:
    """Read channels and programmes from XMLTV (FeedError if it isn't valid XML).

    Read piece by piece (iterparse), letting go of each <channel> and
    <programme> once it's been read, so a guide for thousands of channels
    doesn't need gigabytes of memory as a whole tree would. Python's XML
    reader doesn't fetch outside files or expand external entities, so a
    guide can't make the server read other files.
    """
    guide = ParsedGuide()
    skipped = 0
    root: ET.Element | None = None
    try:
        # Use defusedxml's iterparse: XMLTV data is untrusted, and this blocks XML
        # attacks such as entity expansion (billion laughs) and external entities.
        for event, element in DefusedET.iterparse(io.BytesIO(data), events=("start", "end")):
            if root is None:  # the very first event is the main element starting
                root = element
                if root.tag != "tv":
                    guide.warnings.append(f"guide's main element is <{root.tag}>, expected <tv>; reading it anyway")
                continue
            if event != "end":
                continue
            if element.tag == "channel":
                channel_id = (element.get("id") or "").strip()
                if channel_id:
                    names = [n for d in element.findall("display-name") if (n := _clean(d.text, 255))]
                    guide.display_names[channel_id] = names
            elif element.tag == "programme":
                channel_id = (element.get("channel") or "").strip()
                start = parse_xmltv_time(element.get("start"))
                end = parse_xmltv_time(element.get("stop"))
                if not channel_id or start is None:
                    skipped += 1
                else:
                    if end is None or end <= start:
                        end = start + timedelta(minutes=30)  # no (or a bad) end time: assume 30 minutes
                    guide.programmes.append(
                        ParsedProgramme(
                            channel=channel_id,
                            title=_first_text(element, "title", 500) or UNTITLED,
                            start=start,
                            end=end,
                            description=_first_text(element, "desc", 10_000),
                        )
                    )
            else:
                continue
            root.clear()  # done with it: let go of everything read so far
    except ET.ParseError as error:
        raise FeedError(f"not valid XML ({error})") from error
    if root is None:
        raise FeedError("the guide is empty")
    if skipped:
        guide.warnings.append(f"{skipped} programme(s) without a channel or a readable start time were skipped")
    return guide


# ---------------------------------------------------------------------------
# Refresh: save channels and guide into the database
# ---------------------------------------------------------------------------

_refresh_lock = threading.Lock()


@dataclass
class PlaylistSource:
    """Where the channel list comes from right now.

    origin: "url" or "file" (added on the Live TV page), "env"
    (LIVE_TV_M3U_URL), or "none" (Live TV isn't set up).
    """

    origin: str
    location: str = ""  # the address or path ("" for an uploaded file)
    file_name: str | None = None
    updated_at: datetime | None = None


def _stored_playlist(db: Session) -> LiveTvPlaylist | None:
    return db.get(LiveTvPlaylist, 1)


def playlist_source(db: Session) -> PlaylistSource:
    """The page's playlist if one was added there, else LIVE_TV_M3U_URL, else none."""
    stored = _stored_playlist(db)
    if stored is not None:
        return PlaylistSource(stored.kind, stored.url or "", stored.file_name, stored.updated_at)
    if LIVE_TV_M3U_URL:
        return PlaylistSource("env", LIVE_TV_M3U_URL)
    return PlaylistSource("none")


def is_configured(db: Session) -> dict:
    return {
        "m3u_configured": playlist_source(db).origin != "none",
        "xmltv_configured": bool(LIVE_TV_XMLTV_URL),
    }


def playlist_info(db: Session) -> dict:
    """What the Live TV page shows about the playlist (never the full address: it may hold a login)."""
    source = playlist_source(db)
    shown = redact(source.location) if source.origin in ("url", "env") and source.location else None
    if source.origin == "env" and urlsplit(source.location).scheme.lower() in ("", "file"):
        shown = source.location  # a path on the server carries no login
    return {
        "origin": source.origin,
        "address": shown,
        "file_name": source.file_name,
        "updated_at": source.updated_at,
        "env_configured": bool(LIVE_TV_M3U_URL),
    }


def _read_playlist(db: Session, source: PlaylistSource) -> str:
    if source.origin == "file":
        stored = _stored_playlist(db)
        return (stored.content if stored else None) or ""
    if source.origin == "url":
        return _as_text(load_checked_feed(source.location))
    return _as_text(load_feed(source.location))


@contextlib.contextmanager
def _hold_refresh_lock():
    """Only one refresh (or playlist change) at a time; a second one gets 409."""
    if not _refresh_lock.acquire(blocking=False):
        raise LiveTvError(409, "A Live TV refresh is already running. Try again in a moment.")
    try:
        yield
    finally:
        _refresh_lock.release()


def set_playlist_url(db: Session, url: str) -> dict:
    """Use the playlist at this web address from now on (checked first). Returns the refresh summary.

    The playlist is downloaded and read before anything is saved, so a wrong
    link leaves the current channels as they are (400 with the reason).
    """
    url = url.strip()
    try:
        httpx.URL(url)  # refuses what the downloader couldn't use (e.g. a port above 65535)
        valid = urlsplit(url).scheme.lower() in ("http", "https") and bool(urlsplit(url).hostname)
        urlsplit(url).port  # noqa: B018 - raises ValueError for a malformed port
    except (ValueError, httpx.InvalidURL):
        valid = False
    if not valid:
        raise LiveTvError(400, "Enter a web address starting with http:// or https://.")
    if len(url) > 2000:
        raise LiveTvError(400, "That address is too long.")
    with _hold_refresh_lock():
        try:
            text = _as_text(load_checked_feed(url))
        except FeedError as error:
            raise LiveTvError(400, f"Couldn't load that playlist: {error}") from error
        text, _b64 = unwrap_base64_m3u(text)
        parsed = parse_m3u(text)
        if not parsed[0]:
            raise LiveTvError(400, "No channels were found at that address. Is it an M3U playlist?")
        _store_playlist(db, kind="url", url=url, file_name=None, content=None)
        return _refresh(db, parsed)


def set_playlist_file(db: Session, file_name: str, data: bytes) -> dict:
    """Use an uploaded playlist file from now on. Returns the refresh summary."""
    if len(data) > MAX_UPLOAD_BYTES:
        raise LiveTvError(413, f"That file is larger than {MAX_UPLOAD_BYTES // (1024 * 1024)} MB.")
    text = _as_text(data).replace("\x00", "")
    text, _b64 = unwrap_base64_m3u(text)
    parsed = parse_m3u(text)
    if not parsed[0]:
        raise LiveTvError(400, "No channels were found in that file. Is it an M3U playlist?")
    with _hold_refresh_lock():
        name = _clean(Path(file_name.replace("\\", "/")).name, 255) or "playlist.m3u"
        _store_playlist(db, kind="file", url=None, file_name=name, content=text)
        return _refresh(db, parsed)


def remove_playlist(db: Session) -> dict:
    """Forget the playlist added on the page (LIVE_TV_M3U_URL is used again, if set)."""
    with _hold_refresh_lock():
        stored = _stored_playlist(db)
        if stored is not None:
            db.delete(stored)
            db.commit()
        if LIVE_TV_M3U_URL:
            return _refresh(db)
        return {
            **is_configured(db),
            "status": "not_configured",
            "channels_count": 0,
            "guide_entries_count": 0,
            "warnings": [],
            "errors": [],
        }


def _store_playlist(db: Session, *, kind: str, url: str | None, file_name: str | None, content: str | None) -> None:
    """Remember the page's playlist. Not committed here: saving the channels commits both together."""
    stored = _stored_playlist(db) or LiveTvPlaylist(id=1)
    stored.kind = kind
    stored.url = url
    stored.file_name = file_name
    stored.content = content
    stored.updated_at = datetime.now(UTC)
    db.add(stored)
    db.flush()


def refresh(db: Session) -> dict:
    """Reload the playlist and guide into the database. Safe to repeat.

    Returns a summary: status ("ok", "partial", "not_configured", "error"),
    how many channels and guide entries are stored, and any warnings.
    """
    with _hold_refresh_lock():
        return _refresh(db)


def _refresh(db: Session, parsed: tuple[list[ParsedChannel], list[str]] | None = None) -> dict:
    """The refresh itself (the caller holds _refresh_lock). `parsed`: a playlist already read."""
    warnings: list[str] = []
    errors: list[str] = []
    source = playlist_source(db)
    summary = {**is_configured(db), "status": "ok", "channels_count": 0, "guide_entries_count": 0}

    if source.origin == "none":
        warnings.append("Live TV isn't set up: add a channel playlist on the Live TV page (see livetv/README.md).")
        summary["status"] = "not_configured"
    else:
        try:
            if parsed is not None:
                channels, m3u_warnings = parsed
            else:
                playlist_text, b64_warnings = unwrap_base64_m3u(_read_playlist(db, source))
                warnings += [f"playlist: {w}" for w in b64_warnings]
                channels, m3u_warnings = parse_m3u(playlist_text)
            warnings += [f"playlist: {w}" for w in m3u_warnings]
            if channels:
                _save_channels(db, channels, from_local_file=source_is_local(source))
            else:
                errors.append("playlist: no channels found, so the channel list was left as it was")
        except FeedError as error:
            errors.append(f"playlist: {error}; the channel list was left as it was")

    if LIVE_TV_XMLTV_URL:
        try:
            guide = parse_xmltv(load_feed(LIVE_TV_XMLTV_URL))
            warnings += [f"guide: {w}" for w in guide.warnings]
            unmatched = _save_guide(db, guide)
            if unmatched:
                warnings.append(f"guide: {unmatched} programme(s) didn't match any channel in the playlist")
        except FeedError as error:
            errors.append(f"guide: {error}; the guide was left as it was")
    elif source.origin != "none":
        warnings.append("No programme guide: LIVE_TV_XMLTV_URL is empty, so Now/Next won't show.")

    summary["channels_count"] = db.scalar(select(func.count()).select_from(LiveChannel))
    summary["guide_entries_count"] = db.scalar(select(func.count()).select_from(ProgramGuideEntry))
    if errors and summary["status"] == "ok":
        summary["status"] = "error" if summary["channels_count"] == 0 else "partial"
    summary["warnings"] = warnings
    summary["errors"] = errors
    return summary


def _channel_keys(channels: list[ParsedChannel]) -> list[str]:
    """A stable key per channel (see ParsedChannel.identity), in playlist order.

    Channels that look identical (same guide id, group and name, e.g. two
    backup streams) are told apart by their position among those twins.
    """
    seen: dict[str, int] = {}
    keys = []
    for channel in channels:
        count = seen[channel.identity] = seen.get(channel.identity, 0) + 1
        keys.append("ch:" + hashlib.sha256(f"{channel.identity}\x1f{count}".encode()).hexdigest()[:40])
    return keys


def _save_channels(db: Session, channels: list[ParsedChannel], from_local_file: bool) -> None:
    """Update channels already saved, add new ones, remove ones no longer in the playlist.

    Existing rows are updated in place (not "insert or update"), so a channel
    keeps its id across refreshes and ids aren't used up. Only one refresh
    runs at a time (see refresh), so nothing else changes these rows meanwhile.
    """
    now = datetime.now(UTC)
    wanted = dict(zip(_channel_keys(channels), channels, strict=True))
    existing = {row.channel_key: row for row in db.scalars(select(LiveChannel))}
    for key, channel in wanted.items():
        row = existing.get(key)
        if row is None:
            row = LiveChannel(channel_key=key)
            db.add(row)
        row.name = channel.name
        row.tvg_id = channel.tvg_id
        row.group_title = channel.group_title
        row.logo_url = channel.logo_url
        row.stream_url = channel.stream_url
        row.channel_number = channel.channel_number
        row.from_local_file = from_local_file
        row.updated_at = now
    # Channels that left the playlist go (the database deletes their guide
    # entries with them: ondelete="CASCADE" in models.py).
    for key, row in existing.items():
        if key not in wanted:
            db.delete(row)
    db.commit()


def _save_guide(db: Session, guide: ParsedGuide) -> int:
    """Replace the guide of every channel this guide covers. Returns how many programmes matched no channel.

    Replacing (not "insert or update") means a programme the provider changed
    or cancelled doesn't linger next to its replacement. It happens in one
    transaction, so the page never sees a channel with half a guide.

    Matching (case-insensitive, as IPTV guides vary): a guide channel id
    belongs to every playlist channel with that tvg-id (HD/SD versions often
    share one), else to channels whose name is that id or one of its
    display names.
    """
    by_tvg_id: dict[str, list[int]] = {}
    by_name: dict[str, list[int]] = {}
    for channel in db.scalars(select(LiveChannel)):
        if channel.tvg_id:
            by_tvg_id.setdefault(channel.tvg_id.casefold(), []).append(channel.id)
        else:
            by_name.setdefault(channel.name.casefold(), []).append(channel.id)
    match: dict[str, list[int]] = {}
    for guide_id in {p.channel for p in guide.programmes}:
        found = by_tvg_id.get(guide_id.casefold())
        for name in [guide_id, *guide.display_names.get(guide_id, [])]:
            found = found or by_name.get(name.casefold())
        if found:
            match[guide_id] = found

    cutoff = datetime.now(UTC) - KEEP_ENDED_PROGRAMMES
    unmatched = 0
    rows: dict[tuple, dict] = {}  # keyed like the table's unique rule, so no duplicates
    for programme in guide.programmes:
        channel_ids = match.get(programme.channel)
        if channel_ids is None:
            unmatched += 1
            continue
        if programme.end < cutoff:
            continue  # ended long ago; not worth storing
        for channel_id in channel_ids:
            rows[(channel_id, programme.start, programme.title)] = {
                "channel_id": channel_id,
                "title": programme.title,
                "start_time": programme.start,
                "end_time": programme.end,
                "description": programme.description,
            }

    covered = sorted({channel_id for ids in match.values() for channel_id in ids})
    for index in range(0, len(covered), 1000):
        db.execute(delete(ProgramGuideEntry).where(ProgramGuideEntry.channel_id.in_(covered[index : index + 1000])))
    batch = list(rows.values())
    for index in range(0, len(batch), 1000):
        db.execute(insert(ProgramGuideEntry), batch[index : index + 1000])
    # Tidy up channels the guide no longer covers: drop what ended long ago.
    db.execute(delete(ProgramGuideEntry).where(ProgramGuideEntry.end_time < cutoff))
    db.commit()
    return unmatched


# ---------------------------------------------------------------------------
# Reading channels and the guide
# ---------------------------------------------------------------------------


def _entry_dict(entry: ProgramGuideEntry | None) -> dict | None:
    if entry is None:
        return None
    return {
        "id": entry.id,
        "channel_id": entry.channel_id,
        "title": entry.title,
        "description": entry.description,
        "start_time": entry.start_time,
        "end_time": entry.end_time,
    }


def is_hls_url(url: str) -> bool:
    return urlsplit(url).path.lower().endswith((".m3u8", ".m3u"))


def list_channels(db: Session) -> list[dict]:
    """All channels, in channel-number order, each with what's on now and next."""
    now = datetime.now(UTC)
    channels = list(
        db.scalars(
            select(LiveChannel).order_by(
                LiveChannel.channel_number.asc().nulls_last(), LiveChannel.name, LiveChannel.id
            )
        )
    )
    # Only the first two programmes per channel that haven't ended (now and
    # next), picked by the database ("row_number per channel"), instead of
    # loading days of guide for every channel just to keep two of each.
    position = (
        func.row_number()
        .over(partition_by=ProgramGuideEntry.channel_id, order_by=ProgramGuideEntry.start_time)
        .label("position")
    )
    upcoming = select(ProgramGuideEntry.id, position).where(ProgramGuideEntry.end_time > now).subquery()
    first_two = db.scalars(
        select(ProgramGuideEntry)
        .join(upcoming, upcoming.c.id == ProgramGuideEntry.id)
        .where(upcoming.c.position <= 2)
        .order_by(ProgramGuideEntry.channel_id, ProgramGuideEntry.start_time)
    )
    now_next: dict[int, list[ProgramGuideEntry]] = {}
    for entry in first_two:
        now_next.setdefault(entry.channel_id, []).append(entry)

    result = []
    for channel in channels:
        entries = now_next.get(channel.id, [])
        current = entries[0] if entries and entries[0].start_time <= now else None
        following = [e for e in entries if e is not current]
        result.append(
            {
                "id": channel.id,
                "name": channel.name,
                "channel_number": channel.channel_number,
                "group_title": channel.group_title,
                "logo_url": channel.logo_url,
                "tvg_id": channel.tvg_id,
                "is_hls": is_hls_url(channel.stream_url),
                "now": _entry_dict(current),
                "next": _entry_dict(following[0] if following else None),
            }
        )
    return result


def list_guide(db: Session, channel_id: int | None = None, hours: int = 24) -> list[dict]:
    """Programmes that haven't ended yet, up to `hours` ahead (optionally one channel)."""
    now = datetime.now(UTC)
    query = (
        select(ProgramGuideEntry)
        .where(ProgramGuideEntry.end_time > now, ProgramGuideEntry.start_time < now + timedelta(hours=hours))
        .order_by(ProgramGuideEntry.channel_id, ProgramGuideEntry.start_time)
    )
    if channel_id is not None:
        query = query.where(ProgramGuideEntry.channel_id == channel_id)
    return [_entry_dict(entry) for entry in db.scalars(query.limit(5000))]


# ---------------------------------------------------------------------------
# Relaying a live stream
# ---------------------------------------------------------------------------


# The latest problem playing each channel (for the page to explain a failed
# playback without connecting to the channel a second time: many providers
# allow only one connection per account). Kept in memory, for a minute.
_FAILURE_MEMORY_SECONDS = 60
_recent_failures: dict[int, tuple[float, LiveTvError]] = {}


def remember_failure(channel_id: int, error: LiveTvError) -> None:
    now = time.monotonic()
    for old_id, (when, _) in list(_recent_failures.items()):
        if now - when > _FAILURE_MEMORY_SECONDS:
            del _recent_failures[old_id]
    _recent_failures[channel_id] = (now, error)


def forget_failure(channel_id: int) -> None:
    _recent_failures.pop(channel_id, None)


def recent_failure(channel_id: int) -> LiveTvError | None:
    found = _recent_failures.get(channel_id)
    if found and time.monotonic() - found[0] <= _FAILURE_MEMORY_SECONDS:
        return found[1]
    return None


@dataclass
class OpenStream:
    """A live stream ready to send to the browser."""

    media_type: str
    body: bytes | None = None  # an HLS playlist (already rewritten)
    chunks: AsyncIterator[bytes] | None = None  # a continuous stream
    # 206 when the provider sent just the requested part (a byte range).
    status_code: int = 200
    headers: dict[str, str] = field(default_factory=dict)


# HLS playlists are relayed piece by piece: every address in a playlist is
# replaced by a short-lived token address on this server, and the server
# fetches the real address when the player asks for the token.
#
# Why (found by a Greptile security review): IPTV providers usually put the
# account's username and password in the channel address (e.g.
# https://provider/live/john/s3cret/index.m3u8). The playlist's video pieces
# sit under that same address, so handing the player their real addresses
# would hand every viewer the account's login. With tokens, the provider's
# addresses never leave the server.
#
# The relay only fetches addresses it handed out itself, for that channel,
# for RELAY_TOKEN_SECONDS. And it refuses any that point into a private
# network (your home network, this server, cloud metadata addresses), so a
# provider's playlist can't use the server to reach other machines.
#
# Which hosts may be private (e.g. a TV tuner box on your network): only ones
# you chose yourself. That's a channel's own host when the playlist is your
# own local file (a remote provider's playlist chooses its channel hosts, so
# those get the full check too, found by a Greptile security review), plus
# any host listed in LIVE_TV_TRUSTED_HOSTS (for a remote playlist whose
# channels are on a tuner at home, e.g. "192.168.1.20,hdhomerun.local").
LIVE_TV_TRUSTED_HOSTS = {h.strip().lower() for h in os.environ.get("LIVE_TV_TRUSTED_HOSTS", "").split(",") if h.strip()}


def source_is_local(source: PlaylistSource) -> bool:
    """True when the channel list is your own file on the server (LIVE_TV_M3U_URL set to a path or file://).

    A playlist added on the Live TV page (link or upload) never counts: anyone
    with an administrator sign-in could add one, so its channels get the full
    private-network check. Recorded on each channel when it's saved
    (LiveChannel.from_local_file).
    """
    return source.origin == "env" and urlsplit(source.location).scheme.lower() in ("", "file")


def trusted_channel_host(channel: LiveChannel, source: PlaylistSource) -> str | None:
    """The channel's host if you chose it yourself (see above), else None (fully checked).

    Both must hold: the channel was read from your own file, and your own
    file is still the playlist in use. So channels left from a removed page
    playlist, or from a local file you've since replaced in .env with a web
    address, get the full check even before a refresh replaces them.
    """
    host = (urlsplit(channel.stream_url).hostname or "").lower()
    return host if host and channel.from_local_file and source_is_local(source) else None


RELAY_TOKEN_SECONDS = 10 * 60
RELAY_MAX_TOKENS = 50_000
_relay_tokens: dict[str, tuple[int, str, str | None, float]] = {}  # token -> (channel, address, channel host, expiry)


def _relay_address(channel_id: int, address: str, channel_host: str | None) -> str:
    """A token address on this server standing in for one playlist address."""
    now = time.monotonic()
    if len(_relay_tokens) >= RELAY_MAX_TOKENS:
        for token, (*_, expires) in list(_relay_tokens.items()):
            if expires < now:
                del _relay_tokens[token]
        while len(_relay_tokens) >= RELAY_MAX_TOKENS:  # still full: forget the oldest
            del _relay_tokens[next(iter(_relay_tokens))]
    token = secrets.token_urlsafe(18)
    _relay_tokens[token] = (channel_id, address, channel_host, now + RELAY_TOKEN_SECONDS)
    return f"/api/livetv/stream/{channel_id}/relay/{token}"


def relay_target(channel_id: int, token: str) -> tuple[str, str | None] | None:
    """The real address behind a token (and the channel's own host), if it's valid for this channel.

    Each use renews the token's time: a live channel's sub-playlist is asked
    for again every few seconds under the same token, and must keep working
    for as long as someone watches (found by a Greptile review).
    """
    found = _relay_tokens.get(token)
    now = time.monotonic()
    if found is None or found[0] != channel_id or found[3] < now:
        return None
    _relay_tokens[token] = (*found[:3], now + RELAY_TOKEN_SECONDS)
    return found[1], found[2]


def _rewrite_hls_playlist(text: str, base_url: str, channel_id: int, channel_host: str | None) -> str:
    """Replace every address in an HLS playlist with a relay token address (see above)."""

    def relayed(address: str) -> str:
        absolute = urljoin(base_url, address.strip())
        if urlsplit(absolute).scheme.lower() not in ("http", "https"):
            return address  # e.g. data: addresses carry no login and need no fetching
        return _relay_address(channel_id, absolute, channel_host)

    lines = []
    for line in text.splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#"):
            lines.append(relayed(stripped))
        elif 'URI="' in line:
            lines.append(re.sub(r'URI="([^"]*)"', lambda m: f'URI="{relayed(m.group(1))}"', line))
        else:
            lines.append(line)
    return "\n".join(lines) + "\n"


MAX_RELAY_REDIRECTS = 5
# A partial request ("bytes=0-1023") is passed on to the provider; anything
# else in the Range header is ignored.
_RANGE = re.compile(r"^bytes=\d*-\d*$", re.ASCII)


async def _approved_addresses(host: str, port: int) -> list[str]:
    """The addresses to connect to for a relayed host, all on the public internet.

    Every address the name resolves to must be public, and the connection is
    then made to exactly the address that was checked. Checking a name and
    then connecting by name would let a hostile provider answer "public" for
    the check and "private" a moment later ("DNS rebinding", found by a
    Greptile security review).

    All checked addresses are returned, IPv4 first: Docker containers often
    have no working IPv6, so a provider listing IPv6 first must still work
    (the caller tries the next address when one can't be reached).
    """
    try:
        addresses = await anyio.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise LiveTvError(502, "Couldn't look up the channel's video server.") from error
    ips = list(dict.fromkeys(sockaddr[0] for *_, sockaddr in addresses))  # unique, in order
    if not ips or not all(ipaddress.ip_address(ip).is_global for ip in ips):
        raise LiveTvError(403, "The channel's playlist points at a private network address, which isn't relayed.")
    return sorted(ips, key=lambda ip: ipaddress.ip_address(ip).version)  # IPv4 (4) before IPv6 (6)


async def _send_relayed(
    client: httpx.AsyncClient,
    address: str,
    headers: dict,
    channel_host: str | None,
    refuse_downgrade: bool = False,
) -> tuple[httpx.Response, str]:
    """Fetch an address from a provider's playlist, checking every hop (redirects too).

    Returns the response and the final address (by name, for resolving the
    playlist's relative addresses). The channel's own host, which you
    configured, is connected to normally. refuse_downgrade: an https address
    may not redirect to plain http (used for playlist links added on the
    page, whose ?query usually carries the IPTV login).
    """
    previous_scheme = ""
    for _hop in range(MAX_RELAY_REDIRECTS + 1):
        target = httpx.URL(address)
        if target.scheme not in ("http", "https"):
            raise LiveTvError(502, "The channel's playlist points at an address the relay doesn't support.")
        if refuse_downgrade and previous_scheme == "https" and target.scheme == "http":
            raise LiveTvError(
                502, "The secure (https) address redirected to an insecure (http) one, so it wasn't followed."
            )
        previous_scheme = target.scheme
        host = target.host.lower()
        if (channel_host and host == channel_host) or host in LIVE_TV_TRUSTED_HOSTS:
            request = client.build_request("GET", target, headers=headers)
            response = await client.send(request, stream=True)
        else:
            port = target.port or (443 if target.scheme == "https" else 80)
            response = await _send_to_checked(client, target, headers, await _approved_addresses(host, port))
        if not response.is_redirect:
            return response, str(target)
        location = response.headers.get("location", "")
        await response.aclose()
        address = urljoin(str(target), location)
    raise LiveTvError(502, "The channel's server redirected too many times.")


async def _send_to_checked(
    client: httpx.AsyncClient, target: httpx.URL, headers: dict, ips: list[str]
) -> httpx.Response:
    """Connect to one of the checked addresses, trying the next if one can't be reached.

    The name is kept for the Host header and for checking the HTTPS
    certificate ("sni_hostname"). The name is never looked up again here.
    """
    last_error: httpx.HTTPError | None = None
    for ip in ips:
        request = client.build_request(
            "GET",
            target.copy_with(host=ip),
            headers={**headers, "Host": target.netloc.decode("ascii")},
            extensions={"sni_hostname": target.host},
        )
        try:
            return await client.send(request, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout) as error:
            last_error = error  # e.g. IPv6 unreachable from the container: try the next address
    if last_error is None:  # no address to try (_approved_addresses never returns an empty list)
        raise LiveTvError(502, "Couldn't reach the channel's video server.")
    raise last_error


async def open_stream(
    stream_url: str, channel_id: int, channel_host: str | None, range_header: str | None = None
) -> OpenStream:
    """Connect to a channel's stream and get it ready to relay to the browser.

    Why the backend relays streams: the page asks this server, not the
    provider, so the channel's address (which often contains account
    credentials) isn't handed to the page, and the server's own protections
    apply. For HLS channels the playlist's addresses become relay tokens too
    (see _rewrite_hls_playlist), so no provider address reaches the browser.

    Every fetch (the channel's own address, and addresses from its playlist
    via relay tokens) goes through _send_relayed: private-network
    destinations are refused on every hop, unless the host is one you chose
    (channel_host, from trusted_channel_host; or LIVE_TV_TRUSTED_HOSTS).
    A byte range the player asks for (range_header) is passed on, and the
    provider's partial answer (206) is passed back.

    Done safely:
      - Only http/https addresses from your own playlist are fetched.
      - Explicit time limits: 5 s to connect, 60 s without data on the live
        stream (short provider pauses used to cut channels off). An
        unreachable channel gives 502, a silent one 504, never a hang.
      - The connection to the provider is always closed: when the viewer
        stops watching, when the provider stops sending, or on any error.
    """
    if urlsplit(stream_url).scheme.lower() not in ("http", "https"):
        raise LiveTvError(502, "This channel's stream address isn't http/https, which the relay doesn't support.")

    # Redirects are followed by _send_relayed, which checks each hop.
    client = httpx.AsyncClient(timeout=STREAM_TIMEOUTS, follow_redirects=False)
    # "identity" = please don't compress: continuous streams are passed on
    # byte for byte, and compressed bytes would reach the player unreadable.
    headers = {"Accept-Encoding": "identity"}
    if range_header and _RANGE.fullmatch(range_header.strip()):
        headers["Range"] = range_header.strip()
    # An HLS playlist gets 15 s in all, waiting for the answer's headers
    # included (a server that connects and then says nothing used to hold it
    # for the stream's 60 s read limit; CodeRabbit). Continuous streams keep
    # their longer limits.
    deadline = time.monotonic() + PLAYLIST_DEADLINE_SECONDS
    header_limit = PLAYLIST_DEADLINE_SECONDS if is_hls_url(stream_url) else None
    try:
        with anyio.fail_after(header_limit):
            upstream, final_url = await _send_relayed(client, stream_url, headers, channel_host)
    except LiveTvError:
        await client.aclose()
        raise
    except (httpx.TimeoutException, TimeoutError) as error:
        await client.aclose()
        raise LiveTvError(504, "The channel didn't answer in time; it may be offline.") from error
    except (httpx.HTTPError, OSError) as error:
        await client.aclose()
        raise LiveTvError(502, f"Couldn't reach the channel ({type(error).__name__}); it may be offline.") from error

    if header_limit is None:  # not expected to be a playlist: its 15 s start now
        deadline = time.monotonic() + PLAYLIST_DEADLINE_SECONDS
    if upstream.status_code >= 400:
        status = upstream.status_code
        await upstream.aclose()
        await client.aclose()
        raise LiveTvError(502, f"The channel's server answered HTTP {status}; it may be offline.")

    media_type = upstream.headers.get("content-type", "application/octet-stream").split(";")[0].strip().lower()
    if "mpegurl" in media_type or is_hls_url(final_url):
        try:
            with anyio.fail_after(max(0.1, deadline - time.monotonic())):
                raw = bytearray()
                async for chunk in upstream.aiter_bytes():
                    raw.extend(chunk)
                    if len(raw) > MAX_PLAYLIST_BYTES:
                        raise LiveTvError(502, "The channel's HLS playlist is unexpectedly large.")
            text = _rewrite_hls_playlist(_as_text(bytes(raw)), final_url, channel_id, channel_host)
            return OpenStream(media_type="application/vnd.apple.mpegurl", body=text.encode())
        except (httpx.TimeoutException, TimeoutError) as error:
            raise LiveTvError(504, "The channel stopped answering.") from error
        except httpx.HTTPError as error:
            raise LiveTvError(502, f"The channel's connection failed ({type(error).__name__}).") from error
        finally:
            await upstream.aclose()
            await client.aclose()

    # Only pass on video/audio types. Anything else (say an HTML error page)
    # is labelled as plain data, so a browser never runs it as a web page from
    # this server's address.
    if not media_type.startswith(("video/", "audio/")):
        media_type = "application/octet-stream"
    # A partial answer to a byte range: pass on the status and which part it is.
    passed_on = {}
    if upstream.status_code == 206:
        passed_on = {k: upstream.headers[k] for k in ("content-range", "content-length") if k in upstream.headers}
    if "accept-ranges" in upstream.headers:
        passed_on["accept-ranges"] = upstream.headers["accept-ranges"]
    return OpenStream(
        media_type=media_type,
        chunks=_relay(upstream, client),
        status_code=206 if upstream.status_code == 206 else 200,
        headers=passed_on,
    )


async def _relay(upstream: httpx.Response, client: httpx.AsyncClient) -> AsyncIterator[bytes]:
    """Pass the stream along piece by piece, and always close the provider connection."""
    try:
        async for chunk in upstream.aiter_raw(STREAM_CHUNK_BYTES):
            yield chunk
    except (httpx.TimeoutException, httpx.HTTPError) as error:
        # The provider went silent or dropped the connection mid-stream; the
        # response has already started, so the best we can do is end it.
        logger.info("Live stream ended early: %s", type(error).__name__)
    finally:
        # Shielded so the closing finishes even while the transfer is being
        # cancelled (the viewer left). Same approach as streamer.iter_file.
        with anyio.CancelScope(shield=True), contextlib.suppress(Exception):
            await upstream.aclose()
            await client.aclose()
