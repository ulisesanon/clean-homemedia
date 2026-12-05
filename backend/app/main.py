"""The media server's backend: the program the web player talks to.

What it can do so far (Slice 1):
- GET  /health                              "Are you alive?" Used by Docker and the web page.
- GET  /api/library/status                 Whether the library is being checked, and a change counter.
- GET  /api/media                           List everything in the catalog (with watch progress).
- POST /api/progress/session                A new playback session number (for ordering saves).
- GET  /api/progress/{id}                   Where playback stopped in a video.
- PUT  /api/progress/{id}                   Save where playback is now.
- GET  /api/stream/{id}/direct              Play a video file as it is (supports seeking).
- POST /api/stream/{id}/hls                 Convert a video to HLS so any browser can play it.
- GET  /api/stream/{id}/hls/index.m3u8      Redirects to the current conversion's playlist.
- GET  /api/stream/{id}/hls/{segment_name}  One segment of the current conversion (older links).
- GET  /api/stream/{id}/hls/{version}/{file}  A playlist or segment of one specific conversion.

Live TV (Slice 2, see livetv.py):
- POST /api/livetv/refresh                  Reload the channel playlist (M3U) and guide (XMLTV).
- GET  /api/livetv/channels                 All channels, each with what's on now and next.
- GET  /api/livetv/guide                    Upcoming programmes (optionally ?channel_id=).
- GET  /api/livetv/stream/{channel_id}      Watch a channel (the backend relays its stream).
- GET  /api/livetv/channels/{id}/last-error Why a channel last failed to play (past minute).
- GET  /api/livetv/playlist                 Where the channel list comes from (admins).
- PUT  /api/livetv/playlist/url             Use the playlist at a web address (admins).
- PUT  /api/livetv/playlist/file            Use an uploaded playlist file (admins).
- DELETE /api/livetv/playlist               Forget the page's playlist (admins).

Watch Party (see watchparty.py):
- POST /api/watchparty/rooms                Start a watch party for a video (gives an invite code).
- GET  /api/watchparty/rooms/{code}         A room's playback state, video and who's in it.
- POST /api/watchparty/rooms/{code}/state   Play / pause / seek / heartbeat over plain HTTP.
- WS   /api/watchparty/ws/{code}            Live connection: instant sync with everyone in the room.

How the catalog works: the scanner (indexer.py) finds video files in the
media folder and uses ffprobe to read facts about each one (length, picture
size, codecs, tracks). It runs by itself, when files change and on a timer
(library.py); nobody has to press "scan". It saves one row per file in the
PostgreSQL database (models.py). GET /api/media reads them back.

How playback works: see streamer.py for direct streaming (HTTP 206 range
requests) and HLS (FFmpeg-converted segments).

How resuming works: see progress.py. The player saves its position while
you watch, and the catalog list includes it so the page can show a
progress bar and resume where you left off.
"""

import asyncio
import contextlib
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import quote, urlsplit

import anyio
from fastapi import Depends, FastAPI, Header, HTTPException, Path, Query, Request, WebSocket
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session
from starlette.datastructures import Headers
from starlette.middleware.gzip import GZipMiddleware
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.websockets import WebSocketClose

from app import (
    auth,
    library,
    livetv,
    media_requests,
    metadata,
    progress,
    routes_account,
    routes_library,
    streamer,
    watchparty,
)
from app.db import SessionLocal, get_db, init_db
from app.deps import MAX_ROW_ID, Admin, Adult, MediaId, User, check_viewable, require_signed_in, viewable_item
from app.models import LiveChannel

# Settings come from environment variables set in docker-compose.yml.
# If one is missing, we fall back to a safe default.
#   TRANSCODE_HW_ACCEL: which graphics hardware FFmpeg may use to convert video.
#                       "none" on the Mac (containers can't use its GPU).
#   MEDIA_DIR:          the folder inside the container where your videos are.
TRANSCODE_HW_ACCEL = os.environ.get("TRANSCODE_HW_ACCEL", "none")
MEDIA_DIR = os.environ.get("MEDIA_DIR", "/media")

# Who may talk to the backend (see the security notes further down):
#   ALLOWED_ORIGINS: the web page's own address. Only it may read answers
#                    (CORS) or make changes (scan, convert, save progress).
#   ALLOWED_HOSTS:   the names the backend may be reached by. Set the
#                    ALLOWED_HOSTS environment variable (comma-separated) if
#                    you later reach it by another name.
#
# To use the server from other devices at home (a phone, a TV, the Razer's
# address), list the names or addresses you'll type in the browser in
# PUBLIC_HOSTNAMES (e.g. "192.168.1.50,razer"); both lists include them.
PUBLIC_HOSTNAMES = [h.strip() for h in os.environ.get("PUBLIC_HOSTNAMES", "").split(",") if h.strip()]
FRONTEND_PORT = os.environ.get("FRONTEND_PORT", "3000")
ALLOWED_ORIGINS = [f"http://{host}:{FRONTEND_PORT}" for host in ["localhost", "127.0.0.1", *PUBLIC_HOSTNAMES]] + [
    f"https://{host}" for host in PUBLIC_HOSTNAMES
]
# "host.docker.internal" is how apps in other containers on this computer
# (Sonarr/Radarr webhooks) reach the backend. Allowing it is safe: a web page
# reaching it is still another website (no sign-in cookie, CORS/Origin checks).
ALLOWED_HOSTS = [
    h.strip()
    for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1,host.docker.internal").split(",")
    if h.strip()
] + PUBLIC_HOSTNAMES


def _scheduled_livetv_refresh() -> None:
    """One automatic Live TV refresh (runs in a background thread)."""
    with SessionLocal() as db:
        if not livetv.is_configured(db)["m3u_configured"]:
            return  # Live TV isn't set up (yet): nothing to do, and nothing to log every hour
        try:
            summary = livetv.refresh(db)
            logger.info(
                "Live TV refresh: %s, %d channels, %d guide entries",
                summary["status"],
                summary["channels_count"],
                summary["guide_entries_count"],
            )
            for problem in summary["errors"] + summary["warnings"]:
                logger.warning("Live TV: %s", problem)
        except livetv.LiveTvError as error:
            logger.info("Live TV: skipped automatic refresh (%s)", error.message)


async def _refresh_livetv_regularly() -> None:
    """Refresh the channel list and guide at startup, then every GUIDE_REFRESH_SECONDS.

    Does nothing while Live TV isn't set up (a playlist added on the Live TV
    page is refreshed from then on). A failed refresh is logged and the next
    one is tried on schedule; it never stops the backend.
    """
    while True:
        try:
            await anyio.to_thread.run_sync(_scheduled_livetv_refresh)
        except Exception:
            logger.exception("Live TV: automatic refresh failed; will try again later")
        await asyncio.sleep(livetv.GUIDE_REFRESH_SECONDS)


def _announce_setup_code() -> None:
    """On first start (no accounts yet), print the code needed to create the first one."""
    with SessionLocal() as db:
        if auth.has_users(db):
            return
    logger.warning(
        "No accounts yet. To create the first (administrator) account, open the web page "
        "and enter this setup code: %s  (a new code is made each time the backend starts)",
        auth.SETUP_CODE,
    )


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Runs when the backend starts: make sure the database tables exist, then
    keep the library (new files) and the Live TV guide up to date by themselves."""
    init_db()
    _announce_setup_code()
    library.after_scan(media_requests.mark_available)
    background = [
        asyncio.create_task(_refresh_livetv_regularly()),
        asyncio.create_task(library.run()),
        asyncio.create_task(metadata.run()),
    ]
    yield
    for task in background:  # the backend is stopping
        task.cancel()
    for task in background:
        with contextlib.suppress(asyncio.CancelledError):
            await task


# Every endpoint requires sign-in unless deps.PUBLIC_PATHS lists it (applied
# here, to the whole app, so a new endpoint can't be left open by mistake).
app = FastAPI(title="Media Server", lifespan=lifespan, dependencies=[Depends(require_signed_in)])
app.include_router(routes_account.router)
app.include_router(routes_library.router)

logger = logging.getLogger("uvicorn.error")


class CatchUnexpectedErrors:
    """Safety net: turn any unexpected error into a clear message.

    Without this, an unexpected error reaches the browser without the CORS
    permission (see below), so the web page can't read it and only shows
    "Failed to fetch". The full details still go to the backend logs
    (docker compose logs backend).
    """

    def __init__(self, inner_app):
        self.inner_app = inner_app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.inner_app(scope, receive, send)
            return
        response_started = False

        async def send_and_watch(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
            await send(message)

        try:
            await self.inner_app(scope, receive, send_and_watch)
        except Exception:
            logger.exception("Unexpected error while handling %s", scope.get("path"))
            if response_started:
                raise  # too late to send a different answer
            response = JSONResponse(
                status_code=500,
                content={"detail": "Something went wrong on the server. Details are in the backend logs."},
            )
            await response(scope, receive, send)


@app.exception_handler(media_requests.RequestError)
def request_error_handler(_request: Request, error: media_requests.RequestError) -> JSONResponse:
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})


@app.exception_handler(auth.AuthError)
def auth_error_handler(_request: Request, error: auth.AuthError) -> JSONResponse:
    """Turn a sign-in or account problem into a clear message (401 wrong password, 409, 429...)."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})


@app.exception_handler(RequestValidationError)
def invalid_request_handler(_request: Request, error: RequestValidationError) -> JSONResponse:
    """Answer an invalid request (wrong or missing values) with HTTP 422.

    Same as FastAPI's standard answer, except it doesn't repeat the bad value
    back: some values (like "NaN", not a number) can't be written in a JSON
    reply and would turn a simple "invalid" into a server error.
    """
    details = [
        {"loc": list(problem.get("loc", ())), "msg": problem.get("msg", ""), "type": problem.get("type", "")}
        for problem in error.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": details})


def _origin_of(url: str | None) -> str | None:
    """The "https://site:port" part of a web address (None if there isn't one)."""
    if not url:
        return None
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else None


class RejectOtherWebsites:
    """Refuse requests that another website's page makes through your browser.

    Two checks (context for future changes; both found by Greptile security
    reviews):

    1. Changes (scan, convert, save progress): CORS only stops another
       website from *reading* the backend's answers, not from *sending*
       simple requests, so any page you visit could start scans and long
       FFmpeg conversions. Browsers always say which website these requests
       come from (the "Origin" header), so a change must come from the media
       server's own page.

    2. Everything else, including video: a page can embed
       <video src="http://127.0.0.1:8000/api/stream/1/direct">. Loading video
       needs no CORS permission and sends no Origin, so another website could
       play your videos and read their length and size, and so list what's in
       your library. Modern browsers label every request with
       "Sec-Fetch-Site"; "cross-site" means another website's page asked for
       it. Those requests are refused unless they come from the media
       server's own page (its address is in Origin or Referer; that happens
       when the page is opened at 127.0.0.1 but talks to localhost).

    3. WebSockets (Watch Party): browsers don't apply CORS to WebSockets at
       all, so without this any website you visit could open a connection
       and control your watch parties ("cross-site WebSocket hijacking").
       Browsers always send Origin when opening one, so it must be the media
       server's own page.

    Requests without these browser labels (curl, Docker's health check, and
    later video apps like Infuse) aren't from a web page and are allowed.
    """

    CHANGES = {"POST", "PUT", "PATCH", "DELETE"}

    def __init__(self, inner_app):
        self.inner_app = inner_app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            origin = Headers(scope=scope).get("origin")
            if origin is not None and origin not in ALLOWED_ORIGINS:
                await WebSocketClose(code=1008)(scope, receive, send)  # refused before it opens
                return
        elif scope["type"] == "http" and self._from_another_website(scope):
            response = JSONResponse(status_code=403, content={"detail": "Requests from other websites aren't allowed."})
            await response(scope, receive, send)
            return
        await self.inner_app(scope, receive, send)

    def _from_another_website(self, scope) -> bool:
        headers = Headers(scope=scope)
        origin = headers.get("origin")
        if scope["method"] in self.CHANGES and origin is not None and origin not in ALLOWED_ORIGINS:
            return True
        if headers.get("sec-fetch-site") == "cross-site":
            page = origin or _origin_of(headers.get("referer"))
            return page not in ALLOWED_ORIGINS
        return False


# Order matters: the last one added runs first. So requests go through, in order:
# host check -> compression -> CORS -> other-website check -> error safety net -> the endpoint.

# Added first (runs last): CORS wraps this safety net, so its error
# messages get the CORS permission too.
app.add_middleware(CatchUnexpectedErrors)
app.add_middleware(RejectOtherWebsites)

# The web page runs on port 3000 and the backend on port 8000. Browsers treat
# those as different websites and block the page from reading the backend's
# answers unless the backend says it's allowed ("CORS"). These are the only
# two addresses allowed, both for local development on your own computer.
app.add_middleware(
    CORSMiddleware,
    allow_origins=ALLOWED_ORIGINS,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Content-Type"],  # the only extra header the web page sends
    # The page sends its sign-in cookie with every request.
    allow_credentials=True,
)

# Compression for data answers (JSON). The library list is the big one: with
# 5,000 titles it measured 11.3 MB, and 0.5 MB compressed. Never for video,
# Live TV, pictures or subtitles: they're compressed already, and compressing
# a video answer would waste the processor and break seeking (Range). Those
# paths skip it entirely (a Live TV provider may label video as anything);
# Starlette also skips video/* and image/* answers by itself.
NEVER_COMPRESS_PREFIXES = ("/api/stream/", "/api/livetv/stream/", "/api/images/")


class CompressDataAnswers:
    def __init__(self, app) -> None:
        self.app = app
        # Level 5: nearly the smallest result for a fraction of level 9's work.
        # Big answers are compressed in a worker thread (thread_minimum_size,
        # 128 KB by default), so the server keeps answering meanwhile.
        self.gzip = GZipMiddleware(app, minimum_size=1024, compresslevel=5)

    async def __call__(self, scope, receive, send) -> None:
        path = scope.get("path", "")
        if scope["type"] != "http" or path.startswith(NEVER_COMPRESS_PREFIXES) or path.endswith(".vtt"):
            await self.app(scope, receive, send)
        else:
            await self.gzip(scope, receive, send)


app.add_middleware(CompressDataAnswers)

# Host check (runs first): only answer requests addressed to localhost or
# 127.0.0.1 (plus any names in ALLOWED_HOSTS). Anything else gets "400
# Invalid host header".
#
# Why (context for future changes; found by a Greptile security review): this
# blocks "DNS rebinding". A malicious website can make its own name point to
# 127.0.0.1, so your browser sends its requests to this backend and treats
# them as same-site, which skips CORS entirely; it could then read your
# library, watch history and videos. Those requests still carry the
# attacker's name in the Host header, so checking it stops them.
app.add_middleware(TrustedHostMiddleware, allowed_hosts=ALLOWED_HOSTS)


@app.get("/health")
async def health() -> dict:
    """Quick "I'm alive" check.

    Docker calls this every few seconds to decide whether the backend is
    healthy, and the web page calls it to show the backend's status. It only
    reads settings: it never touches the database or your files, so it is
    always fast. "async" so it never waits for a worker thread: even if every
    thread is busy (say, a flood of sign-in attempts), Docker still sees the
    backend as alive and doesn't restart it.
    """
    return {
        "status": "ok",
        # What conversions actually use ("none" = the processor; if the
        # graphics card failed, this says "none" even if nvenc was asked for).
        "transcode_hw_accel": streamer.effective_hw_accel(),
        "transcode_hw_accel_requested": TRANSCODE_HW_ACCEL,
        "media_dir": MEDIA_DIR,
    }


@app.get("/api/library/status")
def library_status() -> dict:
    """Is the library being checked right now, and when was it last checked?

    "generation" goes up by one whenever videos were added, changed or
    removed: the page compares it with the last one it saw to know when to
    reload the list. There's no scan button: the library updates itself.
    """
    return library.status


class ClosingStreamingResponse(StreamingResponse):
    """A StreamingResponse that always closes its data source when it ends.

    Starlette doesn't close the generator itself when a viewer disconnects
    while it's waiting to send; the generator's clean-up (closing the file,
    or the connection to a Live TV channel) would then wait for Python's
    garbage collector. This closes it right away, shielded so it completes
    even while the request is being cancelled (pattern from litellm's proxy;
    checked against Starlette 1.10's StreamingResponse code).
    """

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            close = getattr(self.body_iterator, "aclose", None)
            if close is not None:
                with anyio.CancelScope(shield=True), contextlib.suppress(Exception):
                    await close()


# ---------------------------------------------------------------------------
# Watch progress
# ---------------------------------------------------------------------------


class ProgressIn(BaseModel):
    """What the player sends when it saves progress.

    Field(ge=0) refuses negative numbers (HTTP 422), and allow_inf_nan=False
    refuses "not a number" values.
    """

    model_config = ConfigDict(allow_inf_nan=False)

    position_seconds: float = Field(ge=0, description="How far in, in seconds")
    duration_seconds: float | None = Field(
        default=None, gt=0, description="The video's length as the player sees it (used if the catalog doesn't know)"
    )
    # Save ordering (see progress.save_progress): the playback session number
    # the server handed this page (POST /api/progress/session), and a save
    # number counting up within it.
    session_number: int | None = Field(default=None, ge=1, le=2**63 - 1, description="From POST /api/progress/session")
    save_seq: int | None = Field(
        default=None, ge=1, le=2**53, description="Save number within the session (1, 2, 3, ...)"
    )


class ProgressOut(BaseModel):
    media_id: int
    position_seconds: float
    duration_seconds: float | None
    completed: bool
    updated_at: datetime | None
    # From watch_history: finishes so far (a rewatch keeps the old ones).
    times_finished: int = 0
    last_finished_at: datetime | None = None


def _progress_or_404(action, *args) -> dict:
    try:
        return action(*args)
    except progress.MediaNotFound as error:
        raise HTTPException(status_code=404, detail="No video with that id in the catalog.") from error


@app.post("/api/progress/session")
def new_playback_session(db: Session = Depends(get_db)) -> dict:
    """Start a playback session: the player asks for one number when it starts.

    Numbers always increase, so the server can tell a newer page's saves
    from an older page's late ones (see progress.save_progress).
    """
    return {"session_number": progress.new_playback_session(db)}


@app.get("/api/progress/{media_id}", response_model=ProgressOut)
def get_progress(media_id: MediaId, user: User, db: Session = Depends(get_db)) -> dict:
    """Where you stopped in a video (position 0 if you never played it)."""
    viewable_item(db, user, media_id)
    return _progress_or_404(progress.get_progress, db, user.id, media_id)


@app.put("/api/progress/{media_id}", response_model=ProgressOut)
def save_progress(media_id: MediaId, body: ProgressIn, user: User, db: Session = Depends(get_db)) -> dict:
    """Save where playback is now. Marks the video finished at 95% or more.

    A save older than the stored one (a lower session number, or a lower save
    number in the same session) is ignored, and the stored, newer progress
    is returned instead.
    """
    viewable_item(db, user, media_id)
    return _progress_or_404(
        progress.save_progress,
        db,
        user.id,
        media_id,
        body.position_seconds,
        body.duration_seconds,
        body.session_number,
        body.save_seq,
    )


# ---------------------------------------------------------------------------
# Streaming
# ---------------------------------------------------------------------------


@app.exception_handler(streamer.StreamError)
def stream_error_handler(_request: Request, error: streamer.StreamError) -> JSONResponse:
    """Turn a streaming problem into a clear message for the web page."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})


@app.get("/api/stream/{media_id}/direct")
def stream_direct(
    media_id: MediaId,
    user: User,
    range_header: str | None = Header(default=None, alias="Range"),
    db: Session = Depends(get_db),
) -> Response:
    """Send a video file as it is, whole or one piece at a time.

    Without a "Range" header the whole file is sent (status 200). With one,
    such as "bytes=0-1023", only those bytes are sent (status 206 "Partial
    Content"); that's how the player seeks. A request for bytes that don't
    exist gets status 416 "Range Not Satisfiable".
    """
    viewable_item(db, user, media_id)
    _item, path = streamer.get_media_file(db, media_id)
    # Hand the database connection back before the video starts. FastAPI only
    # closes this request's session once the whole response has been sent,
    # which for a film is when it ends: 15 viewers (the pool's size) then
    # froze every other request (measured: the library list failed after a
    # 30 s wait). Nothing below needs the database.
    db.close()
    file_size = path.stat().st_size
    headers = {
        "Accept-Ranges": "bytes",
        # "inline" = play in the browser instead of downloading.
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(path.name)}",
    }

    try:
        byte_range = streamer.parse_range(range_header, file_size)
    except streamer.RangeNotSatisfiable:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
        )

    if byte_range is None:
        start, length, status = 0, file_size, 200
    else:
        start, length, status = byte_range.start, byte_range.length, 206
        headers["Content-Range"] = f"bytes {byte_range.start}-{byte_range.end}/{file_size}"
    headers["Content-Length"] = str(length)

    return ClosingStreamingResponse(
        streamer.iter_file(path, start, length),
        status_code=status,
        media_type=streamer.media_type_for(path),
        headers=headers,
    )


@app.post("/api/stream/{media_id}/hls")
def prepare_hls(
    media_id: MediaId,
    user: User,
    audio: Annotated[int, Query(ge=0, le=99, description="Audio track (0 = first)")] = 0,
    quality: Annotated[
        Literal["original", "1080", "720", "480"], Query(description="Largest picture height")
    ] = "original",
    db: Session = Depends(get_db),
) -> dict:
    """Convert a video to HLS (if not already done) and say when playback can start.

    The first time, this answers once the first few seconds are converted;
    the rest converts while you watch ("converting": true, the playlist
    grows). After that, the saved copy in the cache is reused. 409 = still
    starting, ask again in a few seconds.
    """
    viewable_item(db, user, media_id)
    profile = streamer.Profile(audio=audio, height=None if quality == "original" else int(quality))
    return streamer.prepare_hls(db, media_id, profile)


@app.get("/api/stream/{media_id}/hls/index.m3u8")
def hls_playlist(media_id: MediaId, user: User) -> RedirectResponse:
    """The current HLS playlist for a video.

    Redirects to the current conversion's own address
    (/api/stream/{id}/hls/{version}/index.m3u8), so the player then fetches
    every segment from that same conversion, even if the video is converted
    again while it plays (see "HLS conversion versions" in streamer.py).
    """
    check_viewable(user, media_id)
    version = streamer.current_version(media_id)
    return RedirectResponse(
        f"/api/stream/{media_id}/hls/{version}/index.m3u8", status_code=307, headers={"Cache-Control": "no-cache"}
    )


@app.get("/api/stream/{media_id}/hls/{segment_name}")
def hls_segment(media_id: MediaId, segment_name: str, user: User) -> FileResponse:
    """One segment of the *current* conversion (kept for older links).

    Players use the versioned address below, which keeps working for the
    conversion they started with. Only names like "seg_000.ts" are accepted.
    """
    check_viewable(user, media_id)
    return _hls_response(streamer.hls_file(media_id, segment_name), segment_name, immutable=False)


@app.get("/api/stream/{media_id}/hls/{version}/{file_name}")
def hls_versioned_file(media_id: MediaId, version: str, file_name: str, user: User) -> FileResponse:
    """A playlist or segment of one specific conversion (version).

    A version's files never change once it's finished, so browsers may keep
    them (while it's still converting, its playlist grows). Only names like
    "index.m3u8"/"seg_000.ts" and 16-hex-character versions are accepted (see
    streamer.hls_file).
    """
    check_viewable(user, media_id)
    return _hls_response(streamer.hls_file(media_id, file_name, version), file_name, immutable=True)


def _hls_response(path, file_name: str, immutable: bool) -> FileResponse:
    # Path safety: `path` is never built from raw user input here. Both callers
    # get it from streamer.hls_file(), which (1) only accepts file names and
    # versions matching strict patterns (no slashes, no ".."), and (2) calls
    # streamer.resolve_inside(), which resolves the final path and rejects
    # anything outside this video's HLS cache folder. So the FileResponse
    # below can only serve files inside that folder.
    if immutable:
        # "no-cache" = the browser may keep a copy but must ask the server
        # before reusing it (a quick "304 Not Modified" when unchanged). That
        # way the kids' lock runs every time: on a browser shared by an adult
        # and a kid, the kid can't replay pieces the adult's viewing left in
        # the cache (found by a Greptile review). "private": never in a shared cache.
        headers = {"Cache-Control": "private, no-cache"}
    else:
        # The current conversion can be replaced, so always check again.
        headers = {"Cache-Control": "no-cache"}
    if file_name == "index.m3u8":
        # Playlists are tiny. While a video is still converting, its playlist
        # grows (an HLS "EVENT" playlist), and players start such playlists
        # at the newest part, as for live TV. EXT-X-START tells them to start
        # at the beginning instead.
        text = path.read_text(errors="replace")
        if "#EXT-X-START" not in text:
            text = text.replace("#EXTM3U\n", "#EXTM3U\n#EXT-X-START:TIME-OFFSET=0,PRECISE=YES\n", 1)
        # The first segments are 2 s (streamer.HLS_FIRST_SEGMENT_SECONDS), so
        # FFmpeg's first playlists say TARGETDURATION 2 and later ones 4. HLS
        # requires it to stay the same (RFC 8216), so report at least 4 from
        # the start (CodeRabbit review).
        text = re.sub(
            r"^#EXT-X-TARGETDURATION:(\d+)$",
            lambda m: f"#EXT-X-TARGETDURATION:{max(int(m.group(1)), streamer.HLS_SEGMENT_SECONDS)}",
            text,
            count=1,
            flags=re.MULTILINE,
        )
        return Response(text, media_type="application/vnd.apple.mpegurl", headers=headers)
    # Safe: `path` was already validated by streamer.hls_file() (see above).
    return FileResponse(path, media_type="video/mp2t", headers=headers)


# ---------------------------------------------------------------------------
# Live TV (see livetv.py for how playlists, guides and relaying work)
# ---------------------------------------------------------------------------

# Channel ids are database row numbers, so they have the same limits as video ids.
ChannelId = Annotated[int, Path(ge=1, le=MAX_ROW_ID, description="The Live TV channel's id")]


@app.exception_handler(livetv.LiveTvError)
def livetv_error_handler(_request: Request, error: livetv.LiveTvError) -> JSONResponse:
    """Turn a Live TV problem into a clear message for the web page."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})


@app.post("/api/livetv/refresh")
def livetv_refresh(_adult: Adult, db: Session = Depends(get_db)) -> dict:
    """Reload the channel playlist and programme guide. Safe to repeat.

    Always answers with a summary (even when Live TV isn't set up or a feed
    is unreachable): status, channels_count, guide_entries_count, warnings
    and errors.
    """
    return livetv.refresh(db)


@app.get("/api/livetv/channels")
def livetv_channels(_adult: Adult, db: Session = Depends(get_db)) -> dict:
    """All channels with what's on now and next, plus whether Live TV is set up.

    If Live TV has been turned off (no playlist on the page and
    LIVE_TV_M3U_URL emptied), no channels are listed; the saved ones stay in
    the database for when it's turned back on.
    """
    configured = livetv.is_configured(db)
    channels = livetv.list_channels(db) if configured["m3u_configured"] else []
    return {**configured, "channels": channels}


class PlaylistLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2000)


@app.get("/api/livetv/playlist")
def livetv_playlist(_admin: Admin, db: Session = Depends(get_db)) -> dict:
    """Where the channel list comes from: "url"/"file" (added on the page), "env" (.env file) or "none".

    A web address is shown shortened (no login or ?query), never in full.
    """
    return livetv.playlist_info(db)


@app.put("/api/livetv/playlist/url")
def livetv_playlist_url(link: PlaylistLink, _admin: Admin, db: Session = Depends(get_db)) -> dict:
    """Use the M3U playlist at this web address. Checked first: a bad link (400) changes nothing.

    Answers with the refresh summary (like POST /api/livetv/refresh).
    """
    return livetv.set_playlist_url(db, link.url)


@app.put("/api/livetv/playlist/file")
async def livetv_playlist_file(
    request: Request,
    _admin: Admin,
    name: Annotated[str, Query(max_length=255)] = "playlist.m3u",
) -> dict:
    """Use an uploaded M3U file (sent as the request body, at most 50 MB).

    The file is kept in the database, so the automatic refresh keeps reading
    it. Answers with the refresh summary. 400 if no channels are in it.
    """
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > livetv.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="That file is larger than 50 MB.")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > livetv.MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="That file is larger than 50 MB.")

    def save() -> dict:
        with SessionLocal() as db:
            return livetv.set_playlist_file(db, name, bytes(data))

    return await anyio.to_thread.run_sync(save)


@app.delete("/api/livetv/playlist")
def livetv_playlist_remove(_admin: Admin, db: Session = Depends(get_db)) -> dict:
    """Forget the playlist added on the page (the .env file's LIVE_TV_M3U_URL is used again, if set)."""
    return livetv.remove_playlist(db)


@app.get("/api/livetv/guide")
def livetv_guide(
    _adult: Adult,
    channel_id: Annotated[int | None, Query(ge=1, le=MAX_ROW_ID)] = None,
    hours: Annotated[int, Query(ge=1, le=168)] = 24,
    db: Session = Depends(get_db),
) -> dict:
    """Programmes that haven't ended yet (the next 24 hours unless ?hours= says otherwise)."""
    if channel_id is not None and db.get(LiveChannel, channel_id) is None:
        raise HTTPException(status_code=404, detail="No Live TV channel with that id.")
    return {"entries": livetv.list_guide(db, channel_id, hours)}


@app.get("/api/livetv/stream/{channel_id}")
async def livetv_stream(channel_id: ChannelId, _adult: Adult) -> Response:
    """Watch a channel: the backend connects to its stream and passes it along.

    404 = no such channel; 502 = the channel couldn't be reached or refused;
    504 = the channel didn't answer in time. See livetv.open_stream.
    """

    # Look the channel up in a short database session that's closed before
    # streaming starts, so a long viewing doesn't hold a connection.
    def find_stream_url() -> tuple[str, str | None] | None:
        with SessionLocal() as db:
            channel = db.get(LiveChannel, channel_id)
            if channel is None:
                return None
            return channel.stream_url, livetv.trusted_channel_host(channel, livetv.playlist_source(db))

    found = await anyio.to_thread.run_sync(find_stream_url)
    if found is None:
        raise HTTPException(status_code=404, detail="No Live TV channel with that id.")
    stream_url, channel_host = found
    try:
        opened = await livetv.open_stream(stream_url, channel_id, channel_host)
    except livetv.LiveTvError as error:
        livetv.remember_failure(channel_id, error)  # for GET .../last-error
        raise
    livetv.forget_failure(channel_id)
    return _live_response(opened)


@app.get("/api/livetv/stream/{channel_id}/relay/{token}")
async def livetv_relay(
    channel_id: ChannelId,
    token: str,
    _adult: Adult,
    range_header: str | None = Header(default=None, alias="Range"),
) -> Response:
    """One piece of an HLS channel (or a sub-playlist), fetched by the server.

    The token stands for an address from the channel's playlist (see
    livetv._rewrite_hls_playlist), so provider addresses, which often carry
    the account's login, never reach the browser. 404 for an unknown or
    expired token.
    """
    target = livetv.relay_target(channel_id, token)
    if target is None:
        raise HTTPException(status_code=404, detail="This piece of the channel has expired. Reload the channel.")
    address, channel_host = target
    if channel_host is not None:
        # The token was issued while the channel counted as your own file's.
        # Check that still holds (the playlist may have changed since), or a
        # kept token would keep the home-network exemption (CodeRabbit review).
        def still_trusted() -> bool:
            with SessionLocal() as db:
                channel = db.get(LiveChannel, channel_id)
                return (
                    channel is not None
                    and livetv.trusted_channel_host(channel, livetv.playlist_source(db)) == channel_host
                )

        if not await anyio.to_thread.run_sync(still_trusted):
            channel_host = None
    try:
        opened = await livetv.open_stream(address, channel_id, channel_host, range_header=range_header)
    except livetv.LiveTvError as error:
        livetv.remember_failure(channel_id, error)
        raise
    return _live_response(opened)


def _live_response(opened: "livetv.OpenStream") -> Response:
    # Live content changes constantly, so it must never be cached. "nosniff":
    # the browser must use the type we send, never guess another one.
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", **opened.headers}
    if opened.body is not None:
        return Response(content=opened.body, media_type=opened.media_type, headers=headers)
    return ClosingStreamingResponse(
        opened.chunks, status_code=opened.status_code, media_type=opened.media_type, headers=headers
    )


@app.get("/api/livetv/channels/{channel_id}/last-error")
def livetv_last_error(channel_id: ChannelId, _adult: Adult) -> dict:
    """Why this channel last failed to play (in the past minute), or null.

    The player asks this after a playback error, so it can explain the
    problem without connecting to the channel again (providers often allow
    only one connection at a time).
    """
    error = livetv.recent_failure(channel_id)
    if error is None:
        return {"status_code": None, "detail": None}
    return {"status_code": error.status_code, "detail": error.message}


# ---------------------------------------------------------------------------
# Watch Party (see watchparty.py for how rooms, state and broadcasting work)
# ---------------------------------------------------------------------------


@app.exception_handler(watchparty.WatchPartyError)
def watchparty_error_handler(_request: Request, error: watchparty.WatchPartyError) -> JSONResponse:
    """Turn a Watch Party problem into a clear message."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})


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

    def resolved_event(self) -> str:
        if self.event_type is not None:
            return self.event_type
        if self.is_playing is not None:
            return "play" if self.is_playing else "pause"
        return "seek" if self.position_seconds is not None else "heartbeat"


@app.post("/api/watchparty/rooms", status_code=201)
async def create_watch_party(body: CreateRoomIn, user: User) -> dict:
    """Start a watch party for a video. Returns the room (with its invite code) and your member id.

    404 if the video isn't in the catalog; 429 after MAX_ROOMS_PER_HOUR rooms in an hour.
    """
    await anyio.to_thread.run_sync(check_viewable, user, body.media_id)
    watchparty.check_room_allowance(user.id)
    name = body.display_name or user.display_name
    room, member = await watchparty.run_db(watchparty.create_room, body.media_id, body.host_label, name, user.id)
    return {"room": room, "member": member}


@app.get("/api/watchparty/rooms/{room_code}")
async def get_watch_party(room_code: str, user: User) -> dict:
    """A room's playback state, its video, and who's in it (404 for an unknown code)."""
    code = watchparty.normalize_code(room_code)
    state = await watchparty.run_db(watchparty.get_room_state, code, watchparty.hub.connected_member_ids(code))
    await anyio.to_thread.run_sync(check_viewable, user, state["media"]["id"])
    return state


@app.post("/api/watchparty/rooms/{room_code}/state")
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


@app.websocket("/api/watchparty/ws/{room_code}")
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
        websocket, room_code, display_name or user.display_name, member_id, client_id, user.id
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
