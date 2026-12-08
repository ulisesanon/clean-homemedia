"""Sign-in, sign-out, first-time setup, and managing people (see auth.py)."""

import os
from typing import Annotated

from fastapi import APIRouter, Depends, Path, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app import admin_stats, auth
from app.auth import CurrentUser
from app.db import get_db
from app.deps import MAX_ROW_ID, Admin, User, optional_user
from app.models import User as UserRow

router = APIRouter()
UserId = Annotated[int, Path(ge=1, le=MAX_ROW_ID, description="The account's id")]

COOKIE_SECURE = os.environ.get("COOKIE_SECURE", "").strip().lower() in ("1", "true", "yes", "on")


class PinLoginIn(BaseModel):
    profile_id: int = Field(ge=1, le=MAX_ROW_ID)
    pin: str | None = Field(default=None, min_length=4, max_length=6)
    # Only for profiles that still have their password from before PINs (password_login).
    password: str | None = Field(default=None, min_length=1, max_length=auth.PASSWORD_MAX_LENGTH)


class FirstAccountIn(BaseModel):
    setup_code: str = Field(default="", max_length=32)
    display_name: str | None = Field(default=None, max_length=50)
    pin: str | None = Field(default=None, max_length=6)
    username: str | None = Field(default=None, max_length=50)


class NewUserIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=50)
    pin: str | None = Field(default=None, max_length=6)
    username: str | None = Field(default=None, max_length=50)
    is_admin: bool = False
    is_kid: bool = False
    max_rating_level: int = Field(default=4, ge=1, le=4)


class OwnChangesIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=50)
    # Changing or clearing your own PIN needs your current PIN (or old
    # password) if you have one (see auth.change_own_pin).
    current_pin: str | None = Field(default=None, max_length=auth.PASSWORD_MAX_LENGTH)
    pin: str | None = Field(default=None, max_length=6)
    clear_pin: bool = False


class UserChangesIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=50)
    pin: str | None = Field(default=None, max_length=6)
    # The old name for "pin". Refused (not silently ignored), so an old page
    # that sends it isn't told the PIN changed when it didn't (CodeRabbit).
    password: str | None = Field(default=None, max_length=256)
    clear_pin: bool | None = None
    is_admin: bool | None = None
    is_kid: bool | None = None
    max_rating_level: int | None = Field(default=None, ge=1, le=4)


class AdminUnlockIn(BaseModel):
    admin_profile_id: int = Field(ge=1, le=MAX_ROW_ID)
    # The administrator's PIN, or old password if they haven't set a PIN yet.
    pin: str | None = Field(default=None, max_length=auth.PASSWORD_MAX_LENGTH)


class ResetPinIn(BaseModel):
    profile_id: int = Field(ge=1, le=MAX_ROW_ID)
    admin_profile_id: int = Field(ge=1, le=MAX_ROW_ID)
    admin_pin: str | None = Field(default=None, max_length=auth.PASSWORD_MAX_LENGTH)
    new_pin: str | None = Field(default=None, max_length=6)
    clear_pin: bool = False


def _cookie_secure(request: Request) -> bool:
    return COOKIE_SECURE or request.url.scheme == "https"


def _set_session_cookie(response: Response, token: str, request: Request) -> None:
    response.set_cookie(
        auth.SESSION_COOKIE,
        token,
        max_age=int(auth.SESSION_LIFETIME.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(request),
        path="/",
    )


def _set_admin_unlock_cookie(response: Response, token: str, request: Request) -> None:
    response.set_cookie(
        auth.ADMIN_UNLOCK_COOKIE,
        token,
        max_age=int(auth.ADMIN_UNLOCK_LIFETIME.total_seconds()),
        httponly=True,
        samesite="lax",
        secure=_cookie_secure(request),
        path="/",
    )


def _device_tokens(request: Request) -> list[str]:
    """The known-device tokens this browser holds (one per account it signed in to)."""
    value = request.cookies.get(auth.DEVICE_COOKIE, "")[:2000]
    return [t for t in value.split(".") if t][: auth.MAX_DEVICE_TOKENS]


def _remember_device(db: Session, response: Response, request: Request, device_token: str | None) -> None:
    """Re-send the known-device cookie after a sign-in (renewing its lifetime),
    with the new token added if there is one. Tokens that no longer count
    (expired, or from before a PIN change) are dropped first, so they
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
        secure=_cookie_secure(request),
        path="/api/auth",  # only sign-in and PIN checks need it
    )


@router.get("/api/auth/status")
def auth_status(
    request: Request, user: Annotated[CurrentUser | None, Depends(optional_user)], db: Session = Depends(get_db)
) -> dict:
    """Who is signed in (or null), whether setup is needed, and admin-search unlock."""
    unlocked = bool(user and auth.admin_unlock_active(db, request.cookies.get(auth.ADMIN_UNLOCK_COOKIE), user))
    return {
        "user": _with_secret_fields(db, user.id) if user else None,
        "needs_setup": not auth.has_users(db),
        "admin_search_unlocked": unlocked,
    }


@router.get("/api/auth/profiles")
def profiles(db: Session = Depends(get_db)) -> dict:
    """Public profile tiles for the Who's watching screen."""
    return {"profiles": auth.public_profiles(db), "needs_setup": not auth.has_users(db)}


class HouseholdProfileIn(BaseModel):
    display_name: str = Field(min_length=1, max_length=50)
    pin: str | None = Field(default=None, max_length=6)
    is_kid: bool = False
    max_rating_level: int = Field(default=2, ge=1, le=4)


@router.post("/api/auth/profiles", status_code=201)
def add_household_profile(body: HouseholdProfileIn, db: Session = Depends(get_db)) -> dict:
    """Add a family profile from Who's watching (never an administrator)."""
    if not auth.has_users(db):
        raise auth.AuthError(409, "Create the first administrator profile first.")
    auth.allow_public_profile()
    user = auth.create_user(
        db,
        body.pin,
        body.display_name,
        is_admin=False,
        is_kid=body.is_kid,
        max_rating_level=body.max_rating_level,
    )
    return _with_secret_fields(db, user.id)


def _with_secret_fields(db: Session, user_id: int) -> dict:
    row = db.get(UserRow, user_id)
    if row is None:
        raise auth.AuthError(404, "No such account.")
    db.refresh(row)
    return auth.secret_fields(row)


@router.post("/api/auth/setup", status_code=201)
def setup(body: FirstAccountIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    """Create the first account (an administrator) with a PIN and sign in.

    Only works while there are no accounts, and needs the setup code from the
    backend's log (403 if it's wrong), so another device on the network can't
    claim the server first.
    """
    user = auth.create_first_admin(db, body.pin, body.display_name, body.setup_code, _address(request), body.username)
    # Signed in directly: the setup code proved who this is.
    token, device_token = auth.start_session(db, user.id)
    _set_session_cookie(response, token, request)
    _remember_device(db, response, request, device_token)
    return {"user": _with_secret_fields(db, user.id)}


class AdminPinIn(BaseModel):
    admin_profile_id: int = Field(ge=1, le=MAX_ROW_ID)
    setup_code: str = Field(default="", max_length=32)
    pin: str | None = Field(default=None, max_length=6)


@router.post("/api/auth/admin-pin")
def set_admin_pin(body: AdminPinIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    """Give an administrator who has no PIN one, using the setup code from the
    backend's log, and sign in. Refused (409) once the admin has a PIN."""
    user = auth.set_admin_pin_with_setup_code(db, body.admin_profile_id, body.setup_code, body.pin, _address(request))
    token, device_token = auth.start_session(db, user.id)
    _set_session_cookie(response, token, request)
    _remember_device(db, response, request, device_token)
    return {"user": _with_secret_fields(db, user.id)}


@router.post("/api/auth/login")
def login(body: PinLoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    token, user, device_token = auth.login(
        db, body.profile_id, pin=body.pin, password=body.password, device_tokens=_device_tokens(request)
    )
    _set_session_cookie(response, token, request)
    _remember_device(db, response, request, device_token)
    response.delete_cookie(auth.ADMIN_UNLOCK_COOKIE, path="/")
    auth.clear_admin_unlock(request.cookies.get(auth.ADMIN_UNLOCK_COOKIE))
    return {"user": _with_secret_fields(db, user.id)}


@router.post("/api/auth/logout")
def logout(request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    auth.logout(db, request.cookies.get(auth.SESSION_COOKIE))
    auth.clear_admin_unlock(request.cookies.get(auth.ADMIN_UNLOCK_COOKIE))
    response.delete_cookie(auth.SESSION_COOKIE, path="/")
    response.delete_cookie(auth.ADMIN_UNLOCK_COOKIE, path="/")
    return {"signed_out": True}


@router.get("/api/auth/admins")
def admins(user: User, db: Session = Depends(get_db)) -> dict:
    """Administrators a kids' profile can pick for Admin search unlock."""
    if not user.is_kid:
        return {"admins": []}
    return {"admins": auth.list_admins(db)}


@router.post("/api/auth/admin-unlock")
def admin_unlock(
    body: AdminUnlockIn, request: Request, response: Response, user: User, db: Session = Depends(get_db)
) -> dict:
    token = auth.create_admin_unlock(db, user, body.admin_profile_id, body.pin, _device_tokens(request))
    _set_admin_unlock_cookie(response, token, request)
    return {"admin_search_unlocked": True}


@router.post("/api/auth/admin-unlock/logout")
def admin_unlock_logout(request: Request, response: Response, _user: User) -> dict:
    auth.clear_admin_unlock(request.cookies.get(auth.ADMIN_UNLOCK_COOKIE))
    response.delete_cookie(auth.ADMIN_UNLOCK_COOKIE, path="/")
    return {"admin_search_unlocked": False}


@router.post("/api/auth/reset-pin")
def reset_pin(body: ResetPinIn, request: Request, db: Session = Depends(get_db)) -> dict:
    """Set or clear any profile's PIN using an administrator (forgot-PIN / People)."""
    user = auth.reset_pin_with_admin(
        db,
        body.profile_id,
        body.admin_profile_id,
        body.admin_pin,
        body.new_pin,
        clear_pin=body.clear_pin,
        device_tokens=_device_tokens(request),
    )
    return {"ok": True, "profile": _with_secret_fields(db, user.id)}


@router.get("/api/admin/analytics")
def analytics(_admin: Admin, db: Session = Depends(get_db)) -> dict:
    """Library size, recent watching, top titles, requests, Live TV — admin home only."""
    return admin_stats.snapshot(db)


@router.get("/api/users")
def users(_admin: Admin, db: Session = Depends(get_db)) -> list[dict]:
    return auth.list_users(db)


@router.post("/api/users", status_code=201)
def add_user(body: NewUserIn, _admin: Admin, db: Session = Depends(get_db)) -> dict:
    user = auth.create_user(
        db, body.pin, body.display_name, body.is_admin, body.is_kid, body.max_rating_level, body.username
    )
    return _with_secret_fields(db, user.id)


@router.patch("/api/users/{user_id}")
def change_user(user_id: UserId, body: UserChangesIn, admin: Admin, db: Session = Depends(get_db)) -> dict:
    if "password" in body.model_fields_set:
        raise auth.AuthError(422, 'Send the new PIN as "pin". Reload the page if it is an old one.')
    if user_id == admin.id and (body.pin or body.clear_pin):
        # Otherwise this would skip the current-PIN check of "Change my PIN".
        raise auth.AuthError(409, 'Change your own PIN with "Change my PIN".')
    auth.update_user(db, admin, user_id, body.model_dump(exclude_unset=True, exclude={"password"}))
    return _with_secret_fields(db, user_id)


@router.post("/api/users/{user_id}/make-admin")
def make_admin(user_id: UserId, admin: Admin, db: Session = Depends(get_db)) -> dict:
    """Transfer administrator rights to this profile (only one admin allowed)."""
    auth.transfer_admin(db, admin, user_id)
    return _with_secret_fields(db, user_id)


@router.post("/api/users/{user_id}/revoke-admin")
def revoke_admin(user_id: UserId, admin: Admin, db: Session = Depends(get_db)) -> dict:
    """Remove administrator rights from another profile. You remain the admin."""
    auth.revoke_admin(db, admin, user_id)
    return _with_secret_fields(db, user_id)


@router.delete("/api/users/{user_id}")
def remove_user(user_id: UserId, admin: Admin, db: Session = Depends(get_db)) -> dict:
    auth.delete_user(db, admin, user_id)
    return {"deleted": True}


@router.post("/api/auth/password")
def change_own_pin(
    body: OwnChangesIn, user: User, request: Request, response: Response, db: Session = Depends(get_db)
) -> dict:
    """Anyone can change their own display name, and adults can set, change or
    clear their own PIN if they give the current one (403 if it's wrong). A
    new PIN signs out every other browser; this one stays signed in."""
    if body.pin or body.clear_pin:
        user, token, device_token = auth.change_own_pin(
            db,
            user,
            body.current_pin,
            None if body.clear_pin else body.pin,
            body.display_name,
            _device_tokens(request),
        )
        _set_session_cookie(response, token, request)
        # This account's old token no longer counts and is dropped; others are kept.
        _remember_device(db, response, request, device_token)
    elif body.display_name is not None:
        user = auth.update_user(db, user, user.id, {"display_name": body.display_name})
    return _with_secret_fields(db, user.id)


def _address(request: Request) -> str:
    # Only the first-start setup code is counted per address (there's no
    # account to count it against yet).
    return request.client.host if request.client else "unknown"
