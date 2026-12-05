"""Sign-in, sign-out, first-time setup, and managing people (see auth.py)."""

import os
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import auth
from app.auth import CurrentUser
from app.db import get_db
from app.deps import MAX_ROW_ID, Admin, User, optional_user

router = APIRouter()
UserId = Annotated[int, Path(ge=1, le=MAX_ROW_ID, description="The account's id")]

# Set COOKIE_SECURE=true when the site is served over https (e.g. behind a
# reverse proxy or Tailscale HTTPS), so the sign-in cookie is never sent
# over plain http.
COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes", "on")


class Credentials(BaseModel):
    username: str = Field(min_length=1, max_length=50)
    password: str = Field(min_length=1, max_length=auth.PASSWORD_MAX_LENGTH)


class SetupIn(Credentials):
    display_name: str | None = Field(default=None, max_length=50)


class FirstAccountIn(SetupIn):
    # The code printed in the backend's log on first start (see auth.SETUP_CODE).
    setup_code: str = Field(default="", max_length=32)


class NewUserIn(SetupIn):
    is_admin: bool = False
    is_kid: bool = False
    max_rating_level: int = Field(default=4, ge=1, le=4)


class OwnChangesIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=50)
    # Changing your own password needs the current one (see auth.change_own_password).
    current_password: str | None = Field(default=None, max_length=auth.PASSWORD_MAX_LENGTH)
    password: str | None = Field(default=None, max_length=auth.PASSWORD_MAX_LENGTH)


class UserChangesIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=50)
    password: str | None = Field(default=None, max_length=auth.PASSWORD_MAX_LENGTH)
    is_admin: bool | None = None
    is_kid: bool | None = None
    max_rating_level: int | None = Field(default=None, ge=1, le=4)


def _set_session_cookie(response: Response, token: str, request: Request) -> None:
    response.set_cookie(
        auth.SESSION_COOKIE,
        token,
        max_age=int(auth.SESSION_LIFETIME.total_seconds()),
        httponly=True,  # page scripts can't read it
        samesite="lax",  # other websites can't use it
        secure=COOKIE_SECURE or request.url.scheme == "https",
        path="/",
    )


def _device_tokens(request: Request) -> list[str]:
    """The known-device tokens this browser holds (one per account it signed in to)."""
    value = request.cookies.get(auth.DEVICE_COOKIE, "")[:2000]
    return [t for t in value.split(".") if t][: auth.MAX_DEVICE_TOKENS]


def _sign_in(db: Session, username: str, password: str, request: Request, response: Response) -> dict:
    token, user, device_token = auth.login(db, username, password, _device_tokens(request))
    _set_session_cookie(response, token, request)
    _remember_device(db, response, request, device_token)
    return {"user": user.as_dict()}


def _remember_device(db: Session, response: Response, request: Request, device_token: str | None) -> None:
    """Re-send the known-device cookie after a sign-in (renewing its lifetime),
    with the new token added if there is one. Tokens that no longer count
    (expired, or from before a password change) are dropped first, so they
    never push out another account's valid one."""
    kept = auth.valid_device_tokens(db, _device_tokens(request))
    # Newest last; the oldest is forgotten past MAX_DEVICE_TOKENS accounts.
    tokens = [*kept, device_token][-auth.MAX_DEVICE_TOKENS :] if device_token else kept
    if not tokens:
        return
    response.set_cookie(
        auth.DEVICE_COOKIE,
        ".".join(tokens),
        max_age=int(auth.DEVICE_LIFETIME.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=COOKIE_SECURE or request.url.scheme == "https",
        path="/api/auth",  # only sign-in needs it
    )


@router.get("/api/auth/status")
def auth_status(user: Annotated[CurrentUser | None, Depends(optional_user)], db: Session = Depends(get_db)) -> dict:
    """Who is signed in (or null), and whether the first account still needs creating."""
    return {"user": user.as_dict() if user else None, "needs_setup": not auth.has_users(db)}


@router.post("/api/auth/setup", status_code=201)
def setup(body: FirstAccountIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    """Create the first account (an administrator) and sign in.

    Only works while there are no accounts, and needs the setup code from the
    backend's log (403 if it's wrong), so another device on the network can't
    claim the server first.
    """
    user = auth.create_first_admin(
        db, body.username, body.password, body.display_name, body.setup_code, _address(request)
    )
    # Signed in directly: the setup code proved who this is, so wrong
    # passwords someone typed for this name beforehand can't block it.
    token, device_token = auth.start_session(db, user.id)
    _set_session_cookie(response, token, request)
    _remember_device(db, response, request, device_token)
    return {"user": user.as_dict()}


@router.post("/api/auth/login")
def login(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    return _sign_in(db, body.username, body.password, request, response)


@router.post("/api/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    auth.logout(db, request.cookies.get(auth.SESSION_COOKIE))
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    return {"signed_out": True}


@router.get("/api/users")
def users(_admin: Admin, db: Session = Depends(get_db)) -> list[dict]:
    return auth.list_users(db)


@router.post("/api/users", status_code=201)
def add_user(body: NewUserIn, _admin: Admin, db: Session = Depends(get_db)) -> dict:
    user = auth.create_user(
        db, body.username, body.password, body.display_name, body.is_admin, body.is_kid, body.max_rating_level
    )
    return user.as_dict()


@router.patch("/api/users/{user_id}")
def change_user(user_id: UserId, body: UserChangesIn, admin: Admin, db: Session = Depends(get_db)) -> dict:
    if user_id == admin.id and body.password:
        # Otherwise this would skip the current-password check below.
        raise auth.AuthError(409, 'Change your own password with "Change my password".')
    return auth.update_user(db, admin, user_id, body.model_dump(exclude_unset=True)).as_dict()


@router.delete("/api/users/{user_id}")
def remove_user(user_id: UserId, admin: Admin, db: Session = Depends(get_db)) -> dict:
    auth.delete_user(db, admin, user_id)
    return {"deleted": True}


@router.post("/api/auth/password")
def change_own_password(
    body: OwnChangesIn, user: User, request: Request, response: Response, db: Session = Depends(get_db)
) -> dict:
    """Anyone can change their own display name, and adults their own password
    if they give the current one (403 if it's wrong). A new password signs out
    every other browser; this one stays signed in."""
    if body.password:
        if not body.current_password:
            raise auth.AuthError(422, "Enter your current password to choose a new one.")
        # Password and name are saved together (one commit).
        user, token, device_token = auth.change_own_password(
            db, user, body.current_password, body.password, body.display_name
        )
        _set_session_cookie(response, token, request)
        # This account's old token no longer counts and is dropped; others are kept.
        _remember_device(db, response, request, device_token)
    elif body.display_name is not None:
        user = auth.update_user(db, user, user.id, {"display_name": body.display_name})
    return user.as_dict()


def _address(request: Request) -> str:
    # Only the first-start setup code is counted per address (there's no
    # account to count it against yet).
    return request.client.host if request.client else "unknown"
