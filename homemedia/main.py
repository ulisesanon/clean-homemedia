"""App entry point: wires the API, the status page, and the background scanner."""

from __future__ import annotations

import asyncio
import html
import logging
import secrets
import socket
import threading
from contextlib import asynccontextmanager

from pathlib import Path

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__, api, auth, config, db, webdav
from .auth import AuthError
from .security import SECURITY_HEADERS, LoginGuard, client_ip, minutes
from .scanner import Scanner
from .subsonic import make_router
from .tmdb import Metadata
from .videos import VideoScanner

WEB_DIR = Path(__file__).parent / "web"

PLACEHOLDER = """<!doctype html><html><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>homemedia</title>
<style>body{font-family:-apple-system,system-ui,sans-serif;background:#0E0F12;color:#F3F1EC;
max-width:520px;margin:3rem auto;padding:0 16px}a{color:#F2A541}</style></head><body>
<h1>homemedia</h1><p>The homemedia app isn't installed yet.</p>
<p>The server status page is at <a href="/status">/status</a>.</p></body></html>"""

log = logging.getLogger("homemedia")


def split_host(host: str) -> tuple[str, str]:
    """'box.local:4533' -> ('box.local', '4533'); '[fe80::1]:4533' -> ('[fe80::1]', '4533')."""
    if host.startswith("["):
        end = host.find("]")
        rest = host[end + 1:]
        return host[: end + 1], rest[1:] if rest.startswith(":") else ""
    if host.count(":") == 1:
        name, port = host.split(":")
        return name, port
    return host, ""


def create_app(cfg: config.Config, tmdb_client=None, web_dir: Path | None = None) -> FastAPI:
    db.init(cfg.db_path)
    scanner = Scanner(cfg.music_dir, cfg.db_path)
    video_scanner = VideoScanner(cfg.videos_dir, cfg.db_path)
    metadata = Metadata(cfg, tmdb_client)
    video_scanner.after_scan.append(metadata.refresh)
    web_dir = web_dir or WEB_DIR

    def scan_all():
        scanner.scan()
        video_scanner.scan()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async def periodic():
            while True:
                await asyncio.to_thread(scan_all)
                await asyncio.sleep(max(1, cfg.scan_interval_minutes) * 60)

        task = asyncio.create_task(periodic()) if cfg.scan_interval_minutes > 0 else None
        if task is None:
            threading.Thread(target=scan_all, daemon=True).start()
        yield
        if task:
            task.cancel()

    app = FastAPI(title="homemedia", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.scanner = scanner
    app.state.video_scanner = video_scanner
    app.state.metadata = metadata
    guard = LoginGuard()
    app.state.login_guard = guard
    app.include_router(make_router(cfg, scanner, guard))
    app.include_router(webdav.make_router(cfg, guard))
    app.include_router(api.make_router(cfg, guard, video_scanner, metadata))

    # Errors from /api always look like {"error": {"code", "message"}} (see docs/API.md).
    @app.exception_handler(AuthError)
    async def auth_error(request: Request, exc: AuthError):
        return api.error_response(exc)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        if request.url.path.startswith("/api/"):
            return api.error_response(AuthError(400, "bad_request", "Some of the request's values aren't valid."))
        return JSONResponse({"detail": exc.errors()}, status_code=422)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, exc: StarletteHTTPException):
        if request.url.path.startswith("/api/"):
            code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "error")
            return api.error_response(AuthError(exc.status_code, code, str(exc.detail)))
        return JSONResponse({"detail": exc.detail}, status_code=exc.status_code, headers=getattr(exc, "headers", None))

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        for k, v in SECURITY_HEADERS.items():
            response.headers.setdefault(k, v)
        return response

    security = HTTPBasic(auto_error=False)

    def require_login(request: Request, creds: HTTPBasicCredentials | None = Depends(security)):
        """The status page: an admin logged in to the app, or the music app username/password."""
        conn = db.connect(cfg.db_path)
        try:
            row = auth.session_profile(conn, request.cookies.get(auth.SESSION_COOKIE))
        finally:
            conn.close()
        if row is not None and row["kind"] == "admin":
            return
        if creds is None:
            raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, headers={"WWW-Authenticate": "Basic"})
        ip = client_ip(request)
        wait = guard.blocked_for(ip)
        if wait:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Too many wrong passwords. Try again in {minutes(wait)}.",
                headers={"Retry-After": str(wait)},
            )
        ok_user = secrets.compare_digest(creds.username.encode(), cfg.username.encode())
        ok_pass = secrets.compare_digest(creds.password.encode(), cfg.password.encode())
        if not (ok_user and ok_pass):
            guard.failure(ip)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                headers={"WWW-Authenticate": "Basic"},
            )
        guard.success(ip)

    @app.get("/", include_in_schema=False)
    def web_app():
        index = web_dir / "index.html"
        if index.is_file():
            return FileResponse(index, headers={"Cache-Control": "no-cache"})
        return HTMLResponse(PLACEHOLDER)

    @app.get("/status", response_class=HTMLResponse, dependencies=[Depends(require_login)])
    def status_page(request: Request):
        conn = db.connect(cfg.db_path)
        try:
            counts = {
                t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("songs", "albums", "artists", "playlists")
            }
            v = conn.execute(
                """SELECT SUM(kind = 'movie') AS movies,
                          COUNT(DISTINCT CASE WHEN kind = 'episode' THEN show END) AS shows,
                          SUM(kind = 'episode') AS episodes,
                          SUM(problem IS NOT NULL) AS problems
                   FROM videos"""
            ).fetchone()
            problems = conn.execute(
                "SELECT path, problem FROM videos WHERE problem IS NOT NULL ORDER BY path LIMIT 25"
            ).fetchall()
        finally:
            conn.close()
        host = request.headers.get("host") or f"{socket.gethostname()}.local:{cfg.port}"
        # Through `tailscale serve` (HTTPS on a .ts.net address) the apps need
        # https and port 443, not the plain address and port 4533.
        hostname, port = split_host(host)
        secure = (request.headers.get("x-forwarded-proto") == "https" or request.url.scheme == "https"
                  or hostname.endswith(".ts.net"))
        if secure:
            app_url, dav_port, dav_https = f"https://{hostname}", "443", "on"
        else:
            port = port or str(cfg.port)
            app_url, dav_port, dav_https = f"http://{hostname}:{port}", port, "off"
        state = "Scanning now…" if (scanner.scanning or video_scanner.scanning) else f"Last scan: {scanner.last_scan or 'not yet'}"
        e = html.escape
        problem_html = ""
        if problems:
            rows = "".join(
                f"<li><code>{e(r['path'])}</code><br><span class='l'>{e(r['problem'])}</span></li>"
                for r in problems
            )
            more = f"<p class='l'>…and {v['problems'] - len(problems)} more.</p>" if v["problems"] > len(problems) else ""
            problem_html = (
                f"<div class='card'><b>⚠️ {v['problems']} video(s) Infuse may not recognise</b>"
                f"<ul class='p'>{rows}</ul>{more}"
                "<p class='l'>Rename them as suggested, then scan again. "
                "See the naming guide in docs/VIDEOS.md.</p></div>"
            )
        return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(cfg.server_name)}</title>
<style>
 body{{font-family:-apple-system,system-ui,sans-serif;max-width:560px;margin:2rem auto;padding:0 16px;
      background:#f6f6f4;color:#1d1d1f}}
 .card{{background:#fff;border-radius:14px;padding:18px 20px;margin:14px 0;box-shadow:0 1px 3px #0001}}
 .grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;text-align:center}}
 .n{{font-size:1.6rem;font-weight:600}} .l{{color:#666;font-size:.8rem}}
 code{{background:#eee;padding:2px 6px;border-radius:6px;word-break:break-all}}
 ul.p{{padding-left:18px}} ul.p li{{margin:8px 0}}
 button{{font-size:1rem;padding:10px 16px;border-radius:10px;border:0;background:#1d1d1f;color:#fff}}
 @media (prefers-color-scheme:dark){{body{{background:#111;color:#eee}}.card{{background:#1c1c1e}}
   code{{background:#333}}.l{{color:#aaa}}button{{background:#eee;color:#111}}}}
</style></head><body>
<h1>🎵 {e(cfg.server_name)}</h1>
<div class="card grid">
 <div><div class="n">{counts['songs']}</div><div class="l">songs</div></div>
 <div><div class="n">{counts['albums']}</div><div class="l">albums</div></div>
 <div><div class="n">{counts['artists']}</div><div class="l">artists</div></div>
 <div><div class="n">{counts['playlists']}</div><div class="l">playlists</div></div>
</div>
<div class="card grid">
 <div><div class="n">{v['movies'] or 0}</div><div class="l">movies</div></div>
 <div><div class="n">{v['shows'] or 0}</div><div class="l">TV shows</div></div>
 <div><div class="n">{v['episodes'] or 0}</div><div class="l">episodes</div></div>
 <div><div class="n">{v['problems'] or 0}</div><div class="l">to fix</div></div>
</div>
{problem_html}
<div class="card">
 <p>{e(state)}</p>
 <form method="post" action="/status/scan"><button>Scan for new music &amp; videos</button></form>
</div>
<div class="card">
 <b>Connect your phone (Amperfy)</b>
 <p>Server URL: <code>{e(app_url)}</code><br>Username: <code>{e(cfg.username)}</code><br>
 Password: the one you chose during install.</p>
 <p class="l">Music folder on the server: <code>{e(str(cfg.music_dir))}</code></p>
</div>
<div class="card">
 <b>Connect Infuse (videos)</b>
 <p>Add Files → <b>WebDAV</b><br>Address: <code>{e(hostname)}</code><br>
 Port: <code>{e(dav_port)}</code><br>HTTPS: <code>{dav_https}</code><br>
 Path: <code>/dav</code><br>Same username and password as above.</p>
 <p class="l">Videos folder on the server: <code>{e(str(cfg.videos_dir))}</code></p>
</div>
<p class="l">homemedia {__version__}</p>
</body></html>"""

    @app.post("/status/scan", dependencies=[Depends(require_login)])
    def scan_now(request: Request):
        # Only accept the button on our own page, not a form on another website.
        origin = request.headers.get("origin")
        if origin and split_host(origin.split("://", 1)[-1])[0] != split_host(request.headers.get("host", ""))[0]:
            raise HTTPException(status_code=403)
        threading.Thread(target=scan_all, daemon=True).start()
        return RedirectResponse("/status", status_code=303)

    # The web app's files (built separately in homemedia/web/), served as they are.
    if web_dir.is_dir():
        app.mount("/", StaticFiles(directory=web_dir, html=True), name="web")

    return app


def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = config.load()
    app = create_app(cfg)
    log.info("homemedia %s starting on port %d, music folder %s", __version__, cfg.port, cfg.music_dir)
    # proxy_headers (the default) trusts X-Forwarded-For only from this machine,
    # e.g. `tailscale serve`, so login limits still count each device separately.
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="warning", server_header=False)
