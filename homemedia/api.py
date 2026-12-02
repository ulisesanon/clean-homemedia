"""The JSON API the homemedia web app uses (/api/*). The contract is docs/API.md."""

from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse, JSONResponse, Response

from . import auth, db
from .auth import AuthError
from .config import Config
from .library import WATCHED_AT, Library
from .security import LoginGuard, client_ip, minutes

VIDEO_TYPES = {"mp4": "video/mp4", "m4v": "video/mp4", "mov": "video/quicktime"}
ART_KINDS = ("poster", "backdrop", "logo", "still")


def error_response(e: AuthError) -> JSONResponse:
    return JSONResponse({"error": {"code": e.code, "message": e.message}}, status_code=e.status, headers=e.headers)


def is_https(request: Request) -> bool:
    host = request.headers.get("host", "")
    return (request.url.scheme == "https" or request.headers.get("x-forwarded-proto") == "https"
            # `tailscale serve` answers on https://<name>.ts.net (port 443, no port in the address).
            or (host.endswith(".ts.net") and ":" not in host))


def make_router(cfg: Config, guard: LoginGuard, video_scanner=None, metadata=None) -> APIRouter:
    router = APIRouter(prefix="/api")

    # ------------------------------------------------------------ plumbing
    def get_conn():
        conn = db.connect(cfg.db_path)
        try:
            yield conn
        finally:
            conn.close()

    def csrf(request: Request):
        if request.method not in ("GET", "HEAD", "OPTIONS") and \
                request.headers.get(auth.CSRF_HEADER) != auth.CSRF_VALUE:
            raise AuthError(403, "csrf", "Missing the X-Requested-With: homemedia header.")

    def current(request: Request, conn=Depends(get_conn), _=Depends(csrf)):
        row = auth.session_profile(conn, request.cookies.get(auth.SESSION_COOKIE))
        if row is None:
            raise AuthError(401, "not_logged_in", "Please log in.")
        return row

    def admin(profile=Depends(current)):
        if profile["kind"] != "admin":
            raise AuthError(403, "admin_only", "Only an admin can do that.")
        return profile

    async def body(request: Request) -> dict:
        try:
            data = await request.json()
        except (ValueError, UnicodeDecodeError):
            raise AuthError(400, "bad_request", "The request body must be JSON.")
        if not isinstance(data, dict):
            raise AuthError(400, "bad_request", "The request body must be a JSON object.")
        return data

    def check_blocked(request: Request) -> str:
        ip = client_ip(request)
        wait = guard.blocked_for(ip)
        if wait:
            raise AuthError(429, "too_many_attempts",
                            f"Too many wrong passwords or PINs. Try again in {minutes(wait)}.",
                            {"Retry-After": str(wait)})
        return ip

    def check_household_pin(request: Request, conn, pin) -> None:
        """Leaving a kids profile needs the household PIN (if one is set)."""
        stored = auth.household_pin_hash(conn)
        if not stored:
            return
        ip = check_blocked(request)
        if not auth.verify_secret(str(pin or ""), stored):
            guard.failure(ip)
            raise AuthError(403, "wrong_pin", "That PIN isn't right.")
        guard.success(ip)

    def me_body(row) -> dict:
        return {"profile": auth.public_profile(row), "settings": auth.settings_of(row)}

    def no_content() -> Response:
        return Response(status_code=204)

    # ------------------------------------------------------------ profiles and login
    @router.get("/profiles")
    def profiles(conn=Depends(get_conn)):
        rows = conn.execute("SELECT * FROM profiles ORDER BY kind = 'kids', created").fetchall()
        return {"profiles": [{**auth.public_profile(r), "needs": auth.needs(r)} for r in rows]}

    @router.post("/login", dependencies=[Depends(csrf)])
    async def login(request: Request, conn=Depends(get_conn)):
        data = await body(request)
        ip = check_blocked(request)
        row = conn.execute("SELECT * FROM profiles WHERE id = ?", (str(data.get("profile", "")),)).fetchone()
        if row is None:
            raise AuthError(404, "not_found", "No such profile.")
        need = auth.needs(row)
        if need != "nothing":
            secret = data.get(need)
            stored = row["password_hash"] if need == "password" else row["pin_hash"]
            if not isinstance(secret, str) or not auth.verify_secret(secret, stored):
                guard.failure(ip)
                raise AuthError(401, f"wrong_{need}", f"That {'password' if need == 'password' else 'PIN'} isn't right.")
            guard.success(ip)
        old = request.cookies.get(auth.SESSION_COOKIE)
        auth.end_session(conn, old)
        token = auth.start_session(conn, row["id"])
        response = JSONResponse(me_body(row))
        response.set_cookie(auth.SESSION_COOKIE, token, max_age=auth.SESSION_DAYS * 86400, httponly=True,
                            samesite="lax", secure=is_https(request), path="/")
        return response

    async def _leave(request: Request, conn) -> Response:
        token = request.cookies.get(auth.SESSION_COOKIE)
        row = auth.session_profile(conn, token)
        if row is not None and row["kind"] == "kids":
            data = await body(request) if (await request.body()) else {}
            check_household_pin(request, conn, data.get("pin"))
        auth.end_session(conn, token)
        response = no_content()
        response.delete_cookie(auth.SESSION_COOKIE, path="/", httponly=True, samesite="lax",
                               secure=is_https(request))
        return response

    @router.post("/logout", dependencies=[Depends(csrf)])
    async def logout(request: Request, conn=Depends(get_conn)):
        return await _leave(request, conn)

    @router.post("/switch-profile", dependencies=[Depends(csrf)])
    async def switch_profile(request: Request, conn=Depends(get_conn)):
        return await _leave(request, conn)

    @router.get("/me")
    def me(profile=Depends(current)):
        return me_body(profile)

    @router.patch("/me/settings")
    async def patch_settings(request: Request, profile=Depends(current), conn=Depends(get_conn)):
        changes = auth.clean_settings(await body(request))
        settings = {**auth.settings_of(profile), **changes}
        conn.execute("UPDATE profiles SET settings = ? WHERE id = ?", (json.dumps(settings), profile["id"]))
        conn.commit()
        return {"settings": settings}

    # ------------------------------------------------------------ browsing
    @router.get("/home")
    def home(profile=Depends(current), conn=Depends(get_conn)):
        return Library(conn, profile).home()

    @router.get("/library")
    def library(profile=Depends(current), conn=Depends(get_conn), type: str = "all", genre: str | None = None,
                sort: str = "added", offset: int = 0, limit: int = 60):
        if type not in ("all", "movie", "show") or sort not in ("added", "title", "year"):
            raise AuthError(400, "bad_request", "type is all, movie or show; sort is added, title or year.")
        return Library(conn, profile).library(type, genre, sort, max(0, offset), max(1, min(limit, 200)))

    @router.get("/titles/{item_id}")
    def title(item_id: str, profile=Depends(current), conn=Depends(get_conn)):
        out = Library(conn, profile).details(item_id)
        if out is None:
            raise AuthError(404, "not_found", "That title isn't in the library.")
        return out

    @router.delete("/continue/{video_id}")
    def remove_continue(video_id: str, profile=Depends(current), conn=Depends(get_conn)):
        conn.execute("UPDATE progress SET hidden = 1 WHERE profile_id = ? AND video_id = ?", (profile["id"], video_id))
        conn.commit()
        return no_content()

    @router.put("/my-list/{item_id}")
    def add_my_list(item_id: str, profile=Depends(current), conn=Depends(get_conn)):
        if Library(conn, profile).title(item_id) is None:
            raise AuthError(404, "not_found", "That title isn't in the library.")
        conn.execute("INSERT OR IGNORE INTO my_list (profile_id, item_id, added) VALUES (?,?,?)",
                     (profile["id"], item_id, time.time()))
        conn.commit()
        return no_content()

    @router.delete("/my-list/{item_id}")
    def remove_my_list(item_id: str, profile=Depends(current), conn=Depends(get_conn)):
        conn.execute("DELETE FROM my_list WHERE profile_id = ? AND item_id = ?", (profile["id"], item_id))
        conn.commit()
        return no_content()

    def _set_watched(item_id, profile, conn, watched: bool):
        lib = Library(conn, profile)
        ids = lib.playable_ids(item_id)
        if not ids:
            raise AuthError(404, "not_found", "That title isn't in the library.")
        now = time.time()
        for vid in ids:
            conn.execute(
                "INSERT INTO progress (profile_id, video_id, seconds, watched, hidden, updated) VALUES (?,?,0,?,0,?) "
                "ON CONFLICT(profile_id, video_id) DO UPDATE SET seconds = 0, watched = excluded.watched, "
                "hidden = 0, updated = excluded.updated",
                (profile["id"], vid, int(watched), now))
        conn.commit()
        return no_content()

    @router.put("/watched/{item_id}")
    def mark_watched(item_id: str, profile=Depends(current), conn=Depends(get_conn)):
        return _set_watched(item_id, profile, conn, True)

    @router.delete("/watched/{item_id}")
    def mark_unwatched(item_id: str, profile=Depends(current), conn=Depends(get_conn)):
        return _set_watched(item_id, profile, conn, False)

    # ------------------------------------------------------------ playback
    def _file(video) -> Path:
        root = cfg.videos_dir.resolve()
        path = (cfg.videos_dir / video["path"]).resolve()
        try:
            path.relative_to(root)
        except ValueError:
            raise AuthError(404, "not_found", "That video isn't available.")
        if not path.is_file():
            raise AuthError(404, "missing_file", "That video's file isn't there. Is the drive connected?")
        return path

    @router.get("/play/{video_id}")
    def play(video_id: str, profile=Depends(current), conn=Depends(get_conn)):
        lib = Library(conn, profile)
        video = lib.video(video_id)
        if video is None:
            raise AuthError(404, "not_found", "That video isn't in the library.")
        if not video["playable"]:
            raise AuthError(409, "needs_preparing",
                            "This video needs preparing before it can play in the app. "
                            "For now, you can play it in Infuse.")
        _file(video)
        r = conn.execute("SELECT seconds, watched FROM progress WHERE profile_id = ? AND video_id = ?",
                         (profile["id"], video_id)).fetchone()
        start = int(r["seconds"]) if r and not r["watched"] else 0
        return {"url": f"/api/stream/{video_id}", "type": VIDEO_TYPES.get(video["container"], "video/mp4"),
                "start_at": start, "captions": [], "next": lib.next_episode(video_id)}

    @router.api_route("/stream/{video_id}", methods=["GET", "HEAD"])
    def stream(video_id: str, profile=Depends(current), conn=Depends(get_conn)):
        video = Library(conn, profile).video(video_id)
        if video is None or not video["playable"]:
            raise AuthError(404, "not_found", "That video isn't available.")
        # FileResponse handles Range requests, which is what makes seeking work.
        return FileResponse(_file(video), media_type=VIDEO_TYPES.get(video["container"], "video/mp4"),
                            headers={"Cache-Control": "private, no-transform"})

    @router.post("/progress")
    async def progress(request: Request, profile=Depends(current), conn=Depends(get_conn)):
        data = await body(request)
        vid = data.get("id")
        seconds, duration = data.get("seconds"), data.get("duration")
        if not isinstance(seconds, (int, float)) or seconds < 0 or \
                (duration is not None and (not isinstance(duration, (int, float)) or duration <= 0)):
            raise AuthError(400, "bad_request", "seconds must be 0 or more and duration more than 0.")
        lib = Library(conn, profile)
        video = lib.video(str(vid))
        if video is None:
            raise AuthError(404, "not_found", "That video isn't in the library.")
        duration = duration or video["duration"]
        watched = bool(duration and seconds >= WATCHED_AT * duration)
        conn.execute(
            "INSERT INTO progress (profile_id, video_id, seconds, duration, watched, hidden, updated) "
            "VALUES (?,?,?,?,?,0,?) ON CONFLICT(profile_id, video_id) DO UPDATE SET seconds = excluded.seconds, "
            "duration = excluded.duration, watched = excluded.watched, hidden = 0, updated = excluded.updated",
            (profile["id"], vid, 0 if watched else float(seconds), duration, int(watched), time.time()))
        conn.commit()
        return {"watched": watched}

    # ------------------------------------------------------------ artwork
    @router.get("/art/{item_id}/{kind}")
    def art(item_id: str, kind: str, profile=Depends(current), conn=Depends(get_conn), w: int = 342):
        if kind not in ART_KINDS or metadata is None:
            raise AuthError(404, "not_found", "No such image.")
        lib = Library(conn, profile)
        t = lib.title(item_id)
        ep = lib.episode(item_id) if t is None else None
        path = None
        if ep is not None:
            path = ep["still"] if kind == "still" else lib.title(ep["show"])[kind if kind != "still" else "backdrop"]
        elif t is not None:
            path = t["backdrop" if kind == "still" else kind]
        found = metadata.resized(path, max(1, min(w, 4000))) if path else None
        if not found:
            raise AuthError(404, "not_found", "No such image.")
        file, ctype = found
        return FileResponse(file, media_type=ctype, headers={"Cache-Control": "private, max-age=604800"})

    # ------------------------------------------------------------ admin
    def admin_list(conn) -> dict:
        rows = conn.execute("SELECT * FROM profiles ORDER BY kind = 'kids', created").fetchall()
        return {"profiles": [{**auth.public_profile(r), "needs": auth.needs(r),
                              "has_password": bool(r["password_hash"]), "has_pin": bool(r["pin_hash"])}
                             for r in rows],
                "household_pin_set": bool(auth.household_pin_hash(conn))}

    @router.get("/admin/profiles")
    def admin_profiles(_=Depends(admin), conn=Depends(get_conn)):
        return admin_list(conn)

    @router.post("/admin/profiles")
    async def admin_create(request: Request, _=Depends(admin), conn=Depends(get_conn)):
        data = await body(request)
        pid = auth.create_profile(conn, data.get("name", ""), data.get("kind", "member"),
                                  password=data.get("password") or None, pin=data.get("pin") or None,
                                  color=data.get("color"))
        row = conn.execute("SELECT * FROM profiles WHERE id = ?", (pid,)).fetchone()
        return JSONResponse({**auth.public_profile(row), "needs": auth.needs(row)}, status_code=201)

    @router.patch("/admin/profiles/{pid}")
    async def admin_update(pid: str, request: Request, _=Depends(admin), conn=Depends(get_conn)):
        data = await body(request)
        allowed = {"name", "color", "kind", "password", "pin"}
        if set(data) - allowed:
            raise AuthError(400, "bad_request", f"Only {', '.join(sorted(allowed))} can be changed.")
        auth.update_profile(conn, pid, data)
        row = conn.execute("SELECT * FROM profiles WHERE id = ?", (pid,)).fetchone()
        return {**auth.public_profile(row), "needs": auth.needs(row)}

    @router.delete("/admin/profiles/{pid}")
    def admin_delete(pid: str, me=Depends(admin), conn=Depends(get_conn)):
        if pid == me["id"]:
            raise AuthError(400, "cant_delete_self", "You can't delete the profile you're using.")
        auth.delete_profile(conn, pid)
        return no_content()

    @router.put("/admin/household-pin")
    async def admin_household_pin(request: Request, _=Depends(admin), conn=Depends(get_conn)):
        auth.set_household_pin(conn, (await body(request)).get("pin"))
        return no_content()

    @router.post("/admin/scan")
    def admin_scan(_=Depends(admin)):
        if video_scanner is not None:
            threading.Thread(target=video_scanner.scan, daemon=True).start()
        return JSONResponse({"scanning": True}, status_code=202)

    return router
