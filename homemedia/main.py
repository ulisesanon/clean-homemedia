"""App entry point: wires the API, the status page, and the background scanner."""

from __future__ import annotations

import asyncio
import html
import logging
import secrets
import socket
from contextlib import asynccontextmanager

import uvicorn
from fastapi import Depends, FastAPI, HTTPException, Request, status
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.security import HTTPBasic, HTTPBasicCredentials

from . import __version__, config, db
from .scanner import Scanner
from .subsonic import make_router

log = logging.getLogger("homemedia")


def create_app(cfg: config.Config) -> FastAPI:
    db.init(cfg.db_path)
    scanner = Scanner(cfg.music_dir, cfg.db_path)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        async def periodic():
            while True:
                await asyncio.to_thread(scanner.scan)
                await asyncio.sleep(max(1, cfg.scan_interval_minutes) * 60)

        task = asyncio.create_task(periodic()) if cfg.scan_interval_minutes > 0 else None
        if task is None:
            scanner.scan_in_background()
        yield
        if task:
            task.cancel()

    app = FastAPI(title="homemedia", version=__version__, lifespan=lifespan, docs_url=None, redoc_url=None)
    app.state.scanner = scanner
    app.include_router(make_router(cfg, scanner))

    security = HTTPBasic()

    def require_login(creds: HTTPBasicCredentials = Depends(security)):
        ok_user = secrets.compare_digest(creds.username.encode(), cfg.username.encode())
        ok_pass = secrets.compare_digest(creds.password.encode(), cfg.password.encode())
        if not (ok_user and ok_pass):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                headers={"WWW-Authenticate": "Basic"},
            )

    @app.get("/", response_class=HTMLResponse, dependencies=[Depends(require_login)])
    def home(request: Request):
        conn = db.connect(cfg.db_path)
        try:
            counts = {
                t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                for t in ("songs", "albums", "artists", "playlists")
            }
        finally:
            conn.close()
        host = request.headers.get("host") or f"{socket.gethostname()}.local:{cfg.port}"
        state = "Scanning now…" if scanner.scanning else f"Last scan: {scanner.last_scan or 'not yet'}"
        e = html.escape
        return f"""<!doctype html>
<html><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>{e(cfg.server_name)}</title>
<style>
 body{{font-family:-apple-system,system-ui,sans-serif;max-width:560px;margin:2rem auto;padding:0 16px;
      background:#f6f6f4;color:#1d1d1f}}
 .card{{background:#fff;border-radius:14px;padding:18px 20px;margin:14px 0;box-shadow:0 1px 3px #0001}}
 .grid{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;text-align:center}}
 .n{{font-size:1.6rem;font-weight:600}} .l{{color:#666;font-size:.8rem}}
 code{{background:#eee;padding:2px 6px;border-radius:6px}}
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
<div class="card">
 <p>{e(state)}</p>
 <form method="post" action="/scan"><button>Scan for new music</button></form>
</div>
<div class="card">
 <b>Connect your phone (Amperfy)</b>
 <p>Server URL: <code>http://{e(host)}</code><br>Username: <code>{e(cfg.username)}</code><br>
 Password: the one you chose during install.</p>
 <p class="l">Music folder on the server: <code>{e(str(cfg.music_dir))}</code></p>
</div>
<p class="l">homemedia {__version__}</p>
</body></html>"""

    @app.post("/scan", dependencies=[Depends(require_login)])
    def scan_now():
        scanner.scan_in_background()
        return RedirectResponse("/", status_code=303)

    return app


def run() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = config.load()
    app = create_app(cfg)
    log.info("homemedia %s starting on port %d, music folder %s", __version__, cfg.port, cfg.music_dir)
    uvicorn.run(app, host=cfg.host, port=cfg.port, log_level="warning")
