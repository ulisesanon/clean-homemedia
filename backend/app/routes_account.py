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
    # Only for profiles that still have an old long password (needs_pin).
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


class UserChangesIn(BaseModel):
    display_name: str | None = Field(default=None, max_length=50)
    pin: str | None = Field(default=None, max_length=6)
    # Accepted as an alias so older clients that still say "password" keep working
    # until they are updated (value must still be a 4- or 6-digit PIN when set).
    password: str | None = Field(default=None, max_length=6)
    clear_pin: bool | None = None
    is_admin: bool | None = None
    is_kid: bool | None = None
    max_rating_level: int | None = Field(default=None, ge=1, le=4)


class AdminUnlockIn(BaseModel):
    admin_profile_id: int = Field(ge=1, le=MAX_ROW_ID)
    pin: str | None = Field(default=None, max_length=6)


class ResetPinIn(BaseModel):
    profile_id: int = Field(ge=1, le=MAX_ROW_ID)
    admin_profile_id: int = Field(ge=1, le=MAX_ROW_ID)
    admin_pin: str | None = Field(default=None, max_length=6)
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


@router.get("/api/auth/status")
def auth_status(request: Request, user: Annotated[CurrentUser | None, Depends(optional_user)], db: Session = Depends(get_db)) -> dict:
    """Who is signed in (or null), whether setup is needed, and admin-search unlock."""
    unlocked = bool(user and auth.admin_unlock_active(request.cookies.get(auth.ADMIN_UNLOCK_COOKIE), user))
    return {
        "user": user.as_dict() if user else None,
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
    user = auth.create_user(
        db,
        body.pin,
        body.display_name,
        is_admin=False,
        is_kid=body.is_kid,
        max_rating_level=body.max_rating_level,
    )
    row = db.get(UserRow, user.id)
    return {**user.as_dict(), "uses_pin": bool(row.uses_pin) if row else False}


@router.post("/api/auth/setup", status_code=201)
def setup(body: FirstAccountIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    """Create the first account (an administrator) with a PIN and sign in."""
    created = auth.create_first_admin(db, body.pin, body.display_name, body.setup_code, _address(request), body.username)
    token, user, _must = auth.login(db, created.id, _address(request), pin=body.pin)
    _set_session_cookie(response, token, request)
    return {"user": user.as_dict(), "must_set_pin": False}


@router.post("/api/auth/login")
def login(body: PinLoginIn, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    token, user, must_set_pin = auth.login(
        db, body.profile_id, _address(request), pin=body.pin, password=body.password
    )
    _set_session_cookie(response, token, request)
    response.delete_cookie(auth.ADMIN_UNLOCK_COOKIE, path="/")
    auth.clear_admin_unlock(request.cookies.get(auth.ADMIN_UNLOCK_COOKIE))
    return {"user": user.as_dict(), "must_set_pin": must_set_pin}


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
def admin_unlock(body: AdminUnlockIn, request: Request, response: Response, user: User, db: Session = Depends(get_db)) -> dict:
    token = auth.create_admin_unlock(db, user, body.admin_profile_id, body.pin, _address(request))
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
        _address(request),
        clear_pin=body.clear_pin,
    )
    return {"ok": True, "profile": {**user.as_dict(), "uses_pin": bool(db.get(UserRow, user.id).uses_pin)}}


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
    row = db.get(UserRow, user.id)
    return {**user.as_dict(), "uses_pin": bool(row.uses_pin) if row else False}


@router.patch("/api/users/{user_id}")
def change_user(user_id: UserId, body: UserChangesIn, admin: Admin, db: Session = Depends(get_db)) -> dict:
    updated = auth.update_user(db, admin, user_id, body.model_dump(exclude_unset=True))
    row = db.get(UserRow, user_id)
    return {**updated.as_dict(), "uses_pin": bool(row.uses_pin) if row else False}


@router.post("/api/users/{user_id}/make-admin")
def make_admin(user_id: UserId, admin: Admin, db: Session = Depends(get_db)) -> dict:
    """Transfer administrator rights to this profile (only one admin allowed)."""
    updated = auth.transfer_admin(db, admin, user_id)
    row = db.get(UserRow, user_id)
    return {**updated.as_dict(), "uses_pin": bool(row.uses_pin) if row else False}


@router.post("/api/users/{user_id}/revoke-admin")
def revoke_admin(user_id: UserId, admin: Admin, db: Session = Depends(get_db)) -> dict:
    """Remove administrator rights from another profile. You remain the admin."""
    updated = auth.revoke_admin(db, admin, user_id)
    row = db.get(UserRow, user_id)
    return {**updated.as_dict(), "uses_pin": bool(row.uses_pin) if row else False}


@router.delete("/api/users/{user_id}")
def remove_user(user_id: UserId, admin: Admin, db: Session = Depends(get_db)) -> dict:
    auth.delete_user(db, admin, user_id)
    return {"deleted": True}


@router.post("/api/auth/password")
def change_own_pin(body: UserChangesIn, user: User, db: Session = Depends(get_db)) -> dict:
    """Anyone can set, change, or clear their own PIN (and display name)."""
    changes = {
        k: v for k, v in body.model_dump(exclude_unset=True).items() if k in ("pin", "password", "display_name", "clear_pin")
    }
    updated = auth.update_user(db, user, user.id, changes)
    row = db.get(UserRow, user.id)
    return {**updated.as_dict(), "uses_pin": bool(row.uses_pin) if row else False}


def _address(request: Request) -> str:
    return request.client.host if request.client else "unknown"
