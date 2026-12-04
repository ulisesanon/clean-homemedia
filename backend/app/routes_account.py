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
    auth.create_first_admin(db, body.username, body.password, body.display_name, body.setup_code, _address(request))
    token, user = auth.login(db, body.username, body.password, _address(request))
    _set_session_cookie(response, token, request)
    return {"user": user.as_dict()}


@router.post("/api/auth/login")
def login(body: Credentials, request: Request, response: Response, db: Session = Depends(get_db)) -> dict:
    token, user = auth.login(db, body.username, body.password, _address(request))
    _set_session_cookie(response, token, request)
    return {"user": user.as_dict()}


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
    return auth.update_user(db, admin, user_id, body.model_dump(exclude_unset=True)).as_dict()


@router.delete("/api/users/{user_id}")
def remove_user(user_id: UserId, admin: Admin, db: Session = Depends(get_db)) -> dict:
    auth.delete_user(db, admin, user_id)
    return {"deleted": True}


@router.post("/api/auth/password")
def change_own_password(body: UserChangesIn, user: User, db: Session = Depends(get_db)) -> dict:
    """Anyone can change their own password (and display name)."""
    changes = {k: v for k, v in body.model_dump(exclude_unset=True).items() if k in ("password", "display_name")}
    return auth.update_user(db, user, user.id, changes).as_dict()


def _address(request: Request) -> str:
    return request.client.host if request.client else "unknown"
