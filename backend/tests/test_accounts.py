"""Managing people (routes_account.py, auth.py): who may do what with accounts.

Changing your own password and the wrong-password lockout are left out on
purpose: they're being reworked separately.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app import auth
from app.db import SessionLocal
from app.models import User, UserSession
from tests.conftest import FRONTEND_ORIGIN

pytestmark = pytest.mark.usefixtures("empty_db")

HEADERS = {"Origin": FRONTEND_ORIGIN}


def _add_user(client, username: str, **fields) -> dict:
    body = {"username": username, "password": f"{username} password 1", **fields}
    answer = client.post("/api/users", json=body, headers=HEADERS)
    assert answer.status_code == 201, answer.text
    return answer.json()


def _sign_in_as(client, username: str) -> None:
    client.post("/api/auth/logout", headers=HEADERS)
    answer = client.post(
        "/api/auth/login", json={"username": username, "password": f"{username} password 1"}, headers=HEADERS
    )
    assert answer.status_code == 200, answer.text


def _admin_id(client) -> int:
    return client.get("/api/auth/status").json()["user"]["id"]


def test_a_kid_can_never_be_an_administrator(admin):
    kid = _add_user(admin, "kid", is_kid=True, is_admin=True, max_rating_level=2)
    assert kid["is_admin"] is False
    assert kid["is_kid"] is True
    assert kid["max_rating_level"] == 2

    grown_up = _add_user(admin, "parent", is_admin=True)
    changed = admin.patch(f"/api/users/{grown_up['id']}", json={"is_kid": True}, headers=HEADERS).json()
    assert changed["is_kid"] is True
    assert changed["is_admin"] is False  # becoming a kid removes administrator rights


def test_adults_always_see_every_rating(admin):
    adult = _add_user(admin, "adult", max_rating_level=1)
    assert adult["max_rating_level"] == 4
    kid = _add_user(admin, "kid", is_kid=True, max_rating_level=1)
    grown = admin.patch(f"/api/users/{kid['id']}", json={"is_kid": False}, headers=HEADERS).json()
    assert grown["max_rating_level"] == 4


def test_there_is_always_an_administrator(admin):
    me = _admin_id(admin)
    answer = admin.patch(f"/api/users/{me}", json={"is_admin": False}, headers=HEADERS)
    assert answer.status_code == 409
    answer = admin.patch(f"/api/users/{me}", json={"is_kid": True}, headers=HEADERS)
    assert answer.status_code == 409  # would leave no administrator
    assert admin.get("/api/auth/status").json()["user"]["is_admin"] is True
    with SessionLocal() as db:
        assert db.scalar(select(User.is_kid).where(User.id == me)) is False  # nothing was saved


def test_you_cant_delete_yourself_but_can_delete_others(admin):
    me = _admin_id(admin)
    assert admin.delete(f"/api/users/{me}", headers=HEADERS).status_code == 409
    other = _add_user(admin, "other")
    assert admin.delete(f"/api/users/{other['id']}", headers=HEADERS).status_code == 200
    assert [u["username"] for u in admin.get("/api/users").json()] == ["ulises"]
    assert admin.delete(f"/api/users/{other['id']}", headers=HEADERS).status_code == 404


def test_usernames_are_unique_ignoring_case(admin):
    _add_user(admin, "sam")
    answer = admin.post("/api/users", json={"username": "SAM", "password": "another password"}, headers=HEADERS)
    assert answer.status_code == 409


def test_only_administrators_manage_people(admin):
    other = _add_user(admin, "other")
    _sign_in_as(admin, "other")
    assert admin.get("/api/users").status_code == 403
    assert (
        admin.post("/api/users", json={"username": "x2", "password": "long password"}, headers=HEADERS).status_code
        == 403
    )
    assert admin.patch(f"/api/users/{other['id']}", json={"is_admin": True}, headers=HEADERS).status_code == 403
    assert admin.delete("/api/users/1", headers=HEADERS).status_code == 403
    assert admin.get("/api/auth/status").json()["user"]["is_admin"] is False


def test_people_management_refuses_other_websites(admin):
    answer = admin.post(
        "/api/users",
        json={"username": "sneaky", "password": "long password"},
        headers={"Origin": "https://evil.example"},
    )
    assert answer.status_code == 403
    assert [u["username"] for u in admin.get("/api/users").json()] == ["ulises"]


def test_a_password_reset_by_an_administrator_signs_that_person_out(admin):
    from fastapi.testclient import TestClient

    from app.main import app

    other = _add_user(admin, "other")
    their_browser = TestClient(app, base_url="http://localhost")
    _sign_in_as(their_browser, "other")
    assert their_browser.get("/api/auth/status").json()["user"]["username"] == "other"

    answer = admin.patch(f"/api/users/{other['id']}", json={"password": "a brand new password"}, headers=HEADERS)
    assert answer.status_code == 200
    assert their_browser.get("/api/auth/status").json()["user"] is None
    assert their_browser.get("/api/media?version=2").status_code == 401


def test_deleting_someone_signs_them_out(admin):
    from fastapi.testclient import TestClient

    from app.main import app

    other = _add_user(admin, "other")
    their_browser = TestClient(app, base_url="http://localhost")
    _sign_in_as(their_browser, "other")
    admin.delete(f"/api/users/{other['id']}", headers=HEADERS)
    assert their_browser.get("/api/media?version=2").status_code == 401


def test_sign_out_and_expiry_end_a_session(admin):
    token = admin.cookies.get(auth.SESSION_COOKIE)
    with SessionLocal() as db:
        stored = db.scalars(select(UserSession.token_hash)).all()
    assert token not in stored  # only a hash of the token is kept
    assert auth._token_hash(token) in stored

    with SessionLocal() as db:
        db.execute(update(UserSession).values(expires_at=datetime.now(UTC) - timedelta(seconds=1)))
        db.commit()
    assert admin.get("/api/media?version=2").status_code == 401

    answer = admin.post(
        "/api/auth/login", json={"username": "ulises", "password": "correct horse battery"}, headers=HEADERS
    )
    assert answer.status_code == 200
    assert admin.get("/api/media?version=2").status_code == 200
    admin.post("/api/auth/logout", headers=HEADERS)
    admin.cookies.set(auth.SESSION_COOKIE, answer.cookies.get(auth.SESSION_COOKIE) or "")
    assert admin.get("/api/media?version=2").status_code == 401  # the old cookie no longer works


def test_overlong_or_unknown_tokens_are_ignored(client):
    client.cookies.set(auth.SESSION_COOKIE, "x" * 101)
    assert client.get("/api/media?version=2").status_code == 401
    client.cookies.set(auth.SESSION_COOKIE, "made-up-token")
    assert client.get("/api/auth/status").json()["user"] is None
