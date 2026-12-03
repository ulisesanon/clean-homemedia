"""The media server's backend: the program the web player talks to.

What it can do so far (Slice 1):
- GET  /health                              "Are you alive?" Used by Docker and the web page.
- POST /api/index/scan                      Look through the media folder and update the catalog.
- GET  /api/media                           List everything in the catalog (with watch progress).
- POST /api/progress/session                A new playback session number (for ordering saves).
- GET  /api/progress/{id}                   Where playback stopped in a video.
- PUT  /api/progress/{id}                   Save where playback is now.
- GET  /api/stream/{id}/direct              Play a video file as it is (supports seeking).
- POST /api/stream/{id}/hls                 Convert a video to HLS so any browser can play it.
- GET  /api/stream/{id}/hls/index.m3u8      Redirects to the current conversion's playlist.
- GET  /api/stream/{id}/hls/{segment_name}  One segment of the current conversion (older links).
- GET  /api/stream/{id}/hls/{version}/{file}  A playlist or segment of one specific conversion.

How the catalog works: the scanner (indexer.py) finds video files in the
media folder and uses ffprobe to read facts about each one (length, picture
size, codecs). It saves one row per file in the PostgreSQL database
(models.py). GET /api/media then reads those rows back for the web page.

How playback works: see streamer.py for direct streaming (HTTP 206 range
requests) and HLS (FFmpeg-converted segments).

How resuming works: see progress.py. The player saves its position while
you watch, and the catalog list includes it so the page can show a
progress bar and resume where you left off.
"""

import logging
import os
import threading
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Annotated
from urllib.parse import quote, urlsplit

from fastapi import Depends, FastAPI, Header, HTTPException, Path, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select
from sqlalchemy.orm import Session
from starlette.datastructures import Headers
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import progress, streamer
from app.db import get_db, init_db
from app.indexer import scan_media
from app.models import MediaItem, WatchProgress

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
ALLOWED_ORIGINS = ["http://localhost:3000", "http://127.0.0.1:3000"]
ALLOWED_HOSTS = [h.strip() for h in os.environ.get("ALLOWED_HOSTS", "localhost,127.0.0.1").split(",") if h.strip()]


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Runs once when the backend starts: make sure the database tables exist."""
    init_db()
    yield


app = FastAPI(title="Media Server", lifespan=lifespan)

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

    Requests without these browser labels (curl, Docker's health check, and
    later video apps like Infuse) aren't from a web page and are allowed.
    """

    CHANGES = {"POST", "PUT", "PATCH", "DELETE"}

    def __init__(self, inner_app):
        self.inner_app = inner_app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and self._from_another_website(scope):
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
# host check -> CORS -> other-website check -> error safety net -> the endpoint.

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
    allow_methods=["GET", "POST", "PUT"],
    allow_headers=["Content-Type"],  # the only extra header the web page sends
)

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

# Only one scan may run at a time, so two clicks can't trip over each other.
_scan_lock = threading.Lock()


@app.get("/health")
def health() -> dict:
    """Quick "I'm alive" check.

    Docker calls this every few seconds to decide whether the backend is
    healthy, and the web page calls it to show the backend's status. It only
    reads settings: it never touches the database or your files, so it is
    always fast.
    """
    return {
        "status": "ok",
        "transcode_hw_accel": TRANSCODE_HW_ACCEL,
        "media_dir": MEDIA_DIR,
    }


@app.post("/api/index/scan")
def scan(db: Session = Depends(get_db)) -> dict:
    """Scan the media folder and update the catalog.

    Returns a summary: how many video files were found, how many were added
    to or updated in the catalog, how many were skipped (and why), and how
    many catalog entries were removed because their file is gone.
    """
    if not _scan_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A scan is already running. Try again when it finishes.")
    try:
        return scan_media(db)
    finally:
        _scan_lock.release()


class MediaItemOut(BaseModel):
    """What one catalog entry looks like when sent to the web page."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    file_path: str
    title: str
    container_format: str | None
    duration_seconds: float | None
    video_codec: str | None
    audio_codec: str | None
    width: int | None
    height: int | None
    file_size_bytes: int
    last_scanned_at: datetime
    # Watch progress (position 0 and not completed if never played).
    position_seconds: float = 0.0
    completed: bool = False
    progress_updated_at: datetime | None = None


@app.get("/api/media", response_model=list[MediaItemOut])
def list_media(db: Session = Depends(get_db)) -> list[dict]:
    """List everything in the catalog with its watch progress.

    Sorted A to Z by title (then by id for ties). Capital and small letters
    are sorted together, so "apple" and "Banana" come out in the order you'd
    expect.
    """
    # "Outer join": include every video, with its progress row if it has one.
    query = (
        select(MediaItem, WatchProgress)
        .outerjoin(WatchProgress, WatchProgress.media_id == MediaItem.id)
        .order_by(func.lower(MediaItem.title), MediaItem.id)
    )
    results = []
    for item, watch in db.execute(query):
        entry = MediaItemOut.model_validate(item).model_dump()
        if watch is not None:
            entry.update(
                position_seconds=watch.position_seconds,
                completed=watch.completed,
                progress_updated_at=watch.updated_at,
            )
        results.append(entry)
    return results


# A video's catalog number. Limited to what the database can store, so a
# made-up huge number gets a clear "invalid" answer instead of an error.
MediaId = Annotated[int, Path(ge=1, le=2_147_483_647, description="The video's catalog id")]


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
    session_number: int | None = Field(
        default=None, ge=1, le=2**63 - 1, description="From POST /api/progress/session"
    )
    save_seq: int | None = Field(
        default=None, ge=1, le=2**53, description="Save number within the session (1, 2, 3, ...)"
    )


class ProgressOut(BaseModel):
    media_id: int
    position_seconds: float
    duration_seconds: float | None
    completed: bool
    updated_at: datetime | None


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
def get_progress(media_id: MediaId, db: Session = Depends(get_db)) -> dict:
    """Where playback stopped in a video (position 0 if it was never played)."""
    return _progress_or_404(progress.get_progress, db, media_id)


@app.put("/api/progress/{media_id}", response_model=ProgressOut)
def save_progress(media_id: MediaId, body: ProgressIn, db: Session = Depends(get_db)) -> dict:
    """Save where playback is now. Marks the video finished at 95% or more.

    A save older than the stored one (a lower session number, or a lower save
    number in the same session) is ignored, and the stored, newer progress
    is returned instead.
    """
    return _progress_or_404(
        progress.save_progress,
        db,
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
    range_header: str | None = Header(default=None, alias="Range"),
    db: Session = Depends(get_db),
) -> Response:
    """Send a video file as it is, whole or one piece at a time.

    Without a "Range" header the whole file is sent (status 200). With one,
    such as "bytes=0-1023", only those bytes are sent (status 206 "Partial
    Content"); that's how the player seeks. A request for bytes that don't
    exist gets status 416 "Range Not Satisfiable".
    """
    _item, path = streamer.get_media_file(db, media_id)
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

    return StreamingResponse(
        streamer.iter_file(path, start, length),
        status_code=status,
        media_type=streamer.media_type_for(path),
        headers=headers,
    )


@app.post("/api/stream/{media_id}/hls")
def prepare_hls(media_id: MediaId, db: Session = Depends(get_db)) -> dict:
    """Convert a video to HLS (if not already done) and say when it's ready.

    The first time can take a while: FFmpeg converts the whole video before
    this answers. After that, the saved copy in the cache is reused.
    """
    return streamer.prepare_hls(db, media_id)


@app.get("/api/stream/{media_id}/hls/index.m3u8")
def hls_playlist(media_id: MediaId) -> RedirectResponse:
    """The current HLS playlist for a video.

    Redirects to the current conversion's own address
    (/api/stream/{id}/hls/{version}/index.m3u8), so the player then fetches
    every segment from that same conversion, even if the video is converted
    again while it plays (see "HLS conversion versions" in streamer.py).
    """
    version = streamer.current_version(media_id)
    return RedirectResponse(
        f"/api/stream/{media_id}/hls/{version}/index.m3u8", status_code=307, headers={"Cache-Control": "no-cache"}
    )


@app.get("/api/stream/{media_id}/hls/{segment_name}")
def hls_segment(media_id: MediaId, segment_name: str) -> FileResponse:
    """One segment of the *current* conversion (kept for older links).

    Players use the versioned address below, which keeps working for the
    conversion they started with. Only names like "seg_000.ts" are accepted.
    """
    return _hls_response(streamer.hls_file(media_id, segment_name), segment_name, immutable=False)


@app.get("/api/stream/{media_id}/hls/{version}/{file_name}")
def hls_versioned_file(media_id: MediaId, version: str, file_name: str) -> FileResponse:
    """A playlist or segment of one specific conversion (version).

    A version's files never change once it's finished, so browsers may keep
    them. Only names like "index.m3u8"/"seg_000.ts" and 16-hex-character
    versions are accepted (see streamer.hls_file).
    """
    return _hls_response(streamer.hls_file(media_id, file_name, version), file_name, immutable=True)


def _hls_response(path, file_name: str, immutable: bool) -> FileResponse:
    if immutable:
        # Finished conversions never change, so caching them is safe.
        headers = {"Cache-Control": "public, max-age=31536000, immutable"}
    else:
        # The current conversion can be replaced, so always check again.
        headers = {"Cache-Control": "no-cache"}
    media_type = "application/vnd.apple.mpegurl" if file_name == "index.m3u8" else "video/mp2t"
    return FileResponse(path, media_type=media_type, headers=headers)
