"""The media server's backend: the program the web player talks to.

This file starts the app and holds what applies to every request: settings,
the security checks and compression (middleware), error messages, and the
background jobs started at startup. It also answers two quick questions:
- GET  /health                 "Are you alive?" Used by Docker and the web page.
- GET  /api/library/status     Whether the library is being checked, and a change counter.

The endpoints live in one file per area (each lists its own addresses):
- routes_account.py    Sign-in, first-time setup, managing people.
- routes_library.py    The library list, search, requests, posters, the Sonarr/Radarr webhook.
- routes_progress.py   Watch progress (resume where you left off).
- routes_stream.py     Playing videos: direct (HTTP 206 ranges) and HLS conversion.
- routes_livetv.py     Live TV (Slice 2): channels, guide, playlist, stream relay.
- routes_watchparty.py Watch Party rooms and their live connection.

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
from contextlib import asynccontextmanager
from urllib.parse import urlsplit

import anyio
from fastapi import Depends, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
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
    routes_account,
    routes_library,
    routes_livetv,
    routes_progress,
    routes_stream,
    routes_watchparty,
    streamer,
    watchparty,
)
from app.db import SessionLocal, init_db
from app.deps import require_signed_in

# Kept importable from here for older code and tests (it moved to routes_stream.py).
from app.routes_stream import _hls_response  # noqa: F401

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
    """On first start (no accounts yet), print the code needed to create the first
    one. Also while an administrator has no PIN: their tile asks for this code
    to set one (the way back in after a forgotten PIN; docs/security.md)."""
    with SessionLocal() as db:
        if auth.has_users(db):
            if auth.admin_without_pin(db):
                logger.warning(
                    "The administrator's profile has no PIN. On the web page, tap it and enter this "
                    "setup code with a new PIN: %s  (a new code is made each time the backend starts)",
                    auth.SETUP_CODE,
                )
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


# Turn each part's own problems into a clear message for the web page. These
# belong to the whole app (a router can't have its own), so they live here
# with the others above.
@app.exception_handler(streamer.StreamError)
def stream_error_handler(_request: Request, error: streamer.StreamError) -> JSONResponse:
    """Turn a streaming problem into a clear message for the web page."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})


@app.exception_handler(livetv.LiveTvError)
def livetv_error_handler(_request: Request, error: livetv.LiveTvError) -> JSONResponse:
    """Turn a Live TV problem into a clear message for the web page."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})


@app.exception_handler(watchparty.WatchPartyError)
def watchparty_error_handler(_request: Request, error: watchparty.WatchPartyError) -> JSONResponse:
    """Turn a Watch Party problem into a clear message."""
    return JSONResponse(status_code=error.status_code, content={"detail": error.message})


# The endpoints themselves, one file per area. Added after /health and
# /api/library/status so requests are matched in the same order as before.
app.include_router(routes_progress.router)
app.include_router(routes_stream.router)
app.include_router(routes_livetv.router)
app.include_router(routes_watchparty.router)
