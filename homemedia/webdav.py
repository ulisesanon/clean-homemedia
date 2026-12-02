"""Read-only WebDAV share of the videos folder, for Infuse (and Finder, VLC, etc.).

WebDAV is plain HTTP, so it works through the same port as the music API and
over Tailscale with no extra setup. Infuse browses it, plays files directly
(with seeking), downloads them for offline viewing, and looks up posters itself.

Only the minimum needed for reading is implemented: OPTIONS, PROPFIND, GET, HEAD.
"""

from __future__ import annotations

import base64
import hmac
import mimetypes
from datetime import datetime, timezone
from email.utils import formatdate
from pathlib import Path
from urllib.parse import quote, unquote
from xml.sax.saxutils import escape

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, Response

from .config import Config
from .security import LoginGuard, client_ip

PREFIX = "/dav"
DAV_HEADERS = {"DAV": "1", "MS-Author-Via": "DAV", "Allow": "OPTIONS, PROPFIND, GET, HEAD"}

mimetypes.add_type("video/x-matroska", ".mkv")
mimetypes.add_type("video/mp2t", ".ts")
mimetypes.add_type("video/mp2t", ".m2ts")
mimetypes.add_type("text/plain", ".srt")


def _authorized(cfg: Config, request: Request) -> bool:
    header = request.headers.get("authorization", "")
    if not header.lower().startswith("basic "):
        return False
    try:
        user, _, password = base64.b64decode(header[6:]).decode().partition(":")
    except Exception:
        return False
    return hmac.compare_digest(user.encode(), cfg.username.encode()) and hmac.compare_digest(
        password.encode(), cfg.password.encode()
    )


def _resolve(root: Path, subpath: str) -> Path | None:
    """Map a URL path to a file inside root, refusing anything that escapes it."""
    parts = [p for p in unquote(subpath).split("/") if p not in ("", ".")]
    if any(p == ".." or p.startswith(".") for p in parts):
        return None
    target = root.joinpath(*parts) if parts else root
    try:
        target.resolve().relative_to(root.resolve())
    except ValueError:
        return None
    return target


def _href(root: Path, path: Path) -> str:
    rel = path.relative_to(root).as_posix() if path != root else ""
    href = PREFIX + "/" + quote(rel)
    if path.is_dir() and not href.endswith("/"):
        href += "/"
    return href


def _entry(root: Path, path: Path) -> str:
    st = path.stat()
    is_dir = path.is_dir()
    name = path.name if path != root else "Videos"
    modified = formatdate(st.st_mtime, usegmt=True)
    created = datetime.fromtimestamp(st.st_mtime, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    props = [
        f"<D:displayname>{escape(name)}</D:displayname>",
        f"<D:getlastmodified>{modified}</D:getlastmodified>",
        f"<D:creationdate>{created}</D:creationdate>",
    ]
    if is_dir:
        props.append("<D:resourcetype><D:collection/></D:resourcetype>")
    else:
        ctype = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        props += [
            "<D:resourcetype/>",
            f"<D:getcontentlength>{st.st_size}</D:getcontentlength>",
            f"<D:getcontenttype>{ctype}</D:getcontenttype>",
            f'<D:getetag>"{int(st.st_mtime)}-{st.st_size}"</D:getetag>',
        ]
    return (
        f"<D:response><D:href>{escape(_href(root, path))}</D:href>"
        f"<D:propstat><D:prop>{''.join(props)}</D:prop>"
        f"<D:status>HTTP/1.1 200 OK</D:status></D:propstat></D:response>"
    )


def make_router(cfg: Config, guard: LoginGuard | None = None) -> APIRouter:
    router = APIRouter()
    guard = guard or LoginGuard()
    root = cfg.videos_dir

    @router.api_route(PREFIX, methods=["OPTIONS", "PROPFIND", "GET", "HEAD", "PUT", "DELETE", "MKCOL", "MOVE", "COPY", "PROPPATCH", "LOCK", "UNLOCK"])
    @router.api_route(PREFIX + "/{subpath:path}", methods=["OPTIONS", "PROPFIND", "GET", "HEAD", "PUT", "DELETE", "MKCOL", "MOVE", "COPY", "PROPPATCH", "LOCK", "UNLOCK"])
    # A plain `def`: FastAPI runs it in a worker thread, so listing folders or
    # waking a sleeping USB drive never holds up other people's streams.
    def dav(request: Request, subpath: str = ""):
        if request.method == "OPTIONS":
            return Response(status_code=200, headers=DAV_HEADERS)
        ip = client_ip(request)
        wait = guard.blocked_for(ip)
        if wait:
            return Response("Too many wrong passwords. Try again later.", status_code=429, headers={"Retry-After": str(wait)})
        if not _authorized(cfg, request):
            # The first request without credentials is a normal challenge, not a failed login.
            if request.headers.get("authorization"):
                guard.failure(ip)
            return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="homemedia"'})
        guard.success(ip)
        if request.method not in ("PROPFIND", "GET", "HEAD"):
            return Response("This share is read-only.", status_code=403, headers=DAV_HEADERS)

        if not root.is_dir():
            return Response("Videos folder not found on the server.", status_code=404)
        target = _resolve(root, subpath)
        if target is None or not target.exists():
            return Response(status_code=404)

        if request.method == "PROPFIND":
            depth = request.headers.get("depth", "1")
            entries = [_entry(root, target)]
            if target.is_dir() and depth != "0":
                for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                    if child.name.startswith(".") or not (child.is_dir() or child.is_file()):
                        continue
                    try:
                        entries.append(_entry(root, child))
                    except OSError:
                        continue
            body = '<?xml version="1.0" encoding="utf-8"?><D:multistatus xmlns:D="DAV:">' + "".join(entries) + "</D:multistatus>"
            return Response(body, status_code=207, media_type='application/xml; charset="utf-8"', headers=DAV_HEADERS)

        # GET / HEAD
        if target.is_dir():
            # A tiny HTML listing so the share can be checked in a browser.
            items = []
            for child in sorted(target.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower())):
                if child.name.startswith("."):
                    continue
                label = child.name + ("/" if child.is_dir() else "")
                items.append(f'<li><a href="{escape(_href(root, child))}">{escape(label)}</a></li>')
            html = f"<!doctype html><meta charset=utf-8><title>Videos</title><ul>{''.join(items)}</ul>"
            return Response(html, media_type="text/html")
        ctype = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        return FileResponse(target, media_type=ctype)

    return router
