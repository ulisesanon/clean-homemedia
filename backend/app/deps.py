"""Shared checks used by the endpoints: who is signed in, and may they see this?

Every endpoint requires sign-in except the few in PUBLIC_PATHS (the health
check and the sign-in endpoints themselves). This is applied to the whole
app at once in main.py, so a new endpoint can't be left open by mistake.
"""

from typing import Annotated

import anyio
from fastapi import Depends, HTTPException, Path
from fastapi.exceptions import WebSocketException
from sqlalchemy.orm import Session
from starlette.requests import HTTPConnection

from app import auth
from app.auth import CurrentUser
from app.db import SessionLocal
from app.models import MediaItem

# Paths anyone may use without signing in.
# The library webhook checks its own token (Sonarr/Radarr can't sign in).
PUBLIC_PATHS = {
    "/health",
    "/api/auth/status",
    "/api/auth/login",
    "/api/auth/setup",
    "/api/auth/profiles",
    "/api/auth/reset-pin",
    "/api/auth/admin-pin",  # needs the setup code from the backend's log
    "/api/hooks/library",
}
# POST /api/auth/profiles (add a household profile from Who's watching) is the
# same path as GET and is public too — create_household_profile never makes admins.

# Catalog numbers (videos, channels, people) are limited to what the database
# can store, so a made-up huge number gets a clear "invalid" answer.
MAX_ROW_ID = 2_147_483_647
MediaId = Annotated[int, Path(ge=1, le=MAX_ROW_ID, description="The video's catalog id")]

# WebSocket close code for "sign in first" (4000-4999 are free for apps).
CLOSE_NOT_SIGNED_IN = 4401


def _user_for_token(token: str) -> CurrentUser | None:
    with SessionLocal() as db:
        return auth.user_for_token(db, token)


async def optional_user(connection: HTTPConnection) -> CurrentUser | None:
    """The signed-in person (from the session cookie), or None.

    "async": a request without a cookie (like Docker's health check) needs no
    worker thread at all, so it's answered even when every thread is busy.
    The database lookup for a cookie runs in a worker thread.
    """
    token = connection.cookies.get(auth.SESSION_COOKIE)
    if not token:
        return None
    return await anyio.to_thread.run_sync(_user_for_token, token)


async def require_signed_in(
    connection: HTTPConnection, user: Annotated[CurrentUser | None, Depends(optional_user)]
) -> None:
    """Applied to every endpoint: refuse anyone not signed in (except PUBLIC_PATHS)."""
    if user is not None or connection.url.path in PUBLIC_PATHS:
        return
    if connection.scope["type"] == "websocket":
        raise WebSocketException(code=CLOSE_NOT_SIGNED_IN, reason="Sign in first.")
    raise HTTPException(status_code=401, detail="Sign in first.")


def current_user(user: Annotated[CurrentUser | None, Depends(optional_user)]) -> CurrentUser:
    if user is None:
        raise HTTPException(status_code=401, detail="Sign in first.")
    return user


def admin_user(user: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
    if not user.is_admin:
        raise HTTPException(status_code=403, detail="Only an administrator can do that.")
    return user


def adult_user(user: Annotated[CurrentUser, Depends(current_user)]) -> CurrentUser:
    """For things kids' profiles can't use (Live TV, requesting titles)."""
    if user.is_kid:
        raise HTTPException(status_code=403, detail="That isn't available on a kids' profile.")
    return user


User = Annotated[CurrentUser, Depends(current_user)]
Admin = Annotated[CurrentUser, Depends(admin_user)]
Adult = Annotated[CurrentUser, Depends(adult_user)]


def viewable_item(db: Session, user: CurrentUser, media_id: int) -> MediaItem:
    """A catalog entry this person may see. Kids get "not found" for titles
    above their level, so the page can't even tell they exist."""
    item = db.get(MediaItem, media_id)
    if item is None or not auth.may_view(user, item.certification):
        raise HTTPException(status_code=404, detail="No video with that id in the catalog.")
    return item


def check_viewable(user: CurrentUser, media_id: int) -> None:
    """viewable_item in its own short session (for endpoints without one)."""
    if auth.allowed_certifications(user) is None:
        return  # adults may see everything; no lookup needed
    with SessionLocal() as db:
        viewable_item(db, user, media_id)
