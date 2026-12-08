"""Managing people (routes_account.py, auth.py): who may do what with accounts.

Changing your own PIN and the wrong-PIN limit are in test_account_security.py.
"""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, update

from app import auth
from app.db import SessionLocal
from app.models import User, UserSession
from tests.conftest import ADMIN_PIN, FRONTEND_ORIGIN, add_video, sign_in

pytestmark = pytest.mark.usefixtures("empty_db")

HEADERS = {"Origin": FRONTEND_ORIGIN}


USER_PIN = "1111"  # adults' PIN in these tests (kids' profiles have none)


def _add_user(client, username: str, **fields) -> dict:
    body = {"username": username, "display_name": username, "pin": USER_PIN, **fields}
    answer = client.post("/api/users", json=body, headers=HEADERS)
    assert answer.status_code == 201, answer.text
    return answer.json()


def _sign_in_as(client, username: str) -> None:
    client.post("/api/auth/logout", headers=HEADERS)
    with SessionLocal() as db:
        profile_id = db.scalar(select(User.id).where(User.username == username))
    answer = sign_in(client, profile_id, USER_PIN)
    assert answer.status_code == 200, answer.text


def _admin_id(client) -> int:
    return client.get("/api/auth/status").json()["user"]["id"]


def test_a_kid_can_never_be_an_administrator(admin):
    kid = _add_user(admin, "kid", is_kid=True, is_admin=True, max_rating_level=2)
    assert kid["is_admin"] is False
    assert kid["is_kid"] is True
    assert kid["max_rating_level"] == 2

    # There is only ever one administrator: asking for a second is refused.
    assert (
        admin.post("/api/users", json={"display_name": "parent", "is_admin": True}, headers=HEADERS).status_code == 409
    )
    grown_up = _add_user(admin, "parent")
    assert admin.post(f"/api/users/{kid['id']}/make-admin", headers=HEADERS).status_code == 409
    changed = admin.patch(f"/api/users/{grown_up['id']}", json={"is_kid": True}, headers=HEADERS).json()
    assert changed["is_kid"] is True
    assert changed["is_admin"] is False
    assert changed["uses_pin"] is False  # turning into a kid drops the adult PIN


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
    answer = admin.post("/api/users", json={"username": "SAM", "display_name": "Sam"}, headers=HEADERS)
    assert answer.status_code == 409


def test_only_administrators_manage_people(admin):
    other = _add_user(admin, "other")
    _sign_in_as(admin, "other")
    assert admin.get("/api/users").status_code == 403
    assert admin.post("/api/users", json={"username": "x2", "display_name": "x2"}, headers=HEADERS).status_code == 403
    assert admin.patch(f"/api/users/{other['id']}", json={"is_admin": True}, headers=HEADERS).status_code == 403
    assert admin.delete("/api/users/1", headers=HEADERS).status_code == 403
    assert admin.get("/api/auth/status").json()["user"]["is_admin"] is False


def test_people_management_refuses_other_websites(admin):
    answer = admin.post(
        "/api/users",
        json={"username": "sneaky", "display_name": "sneaky"},
        headers={"Origin": "https://evil.example"},
    )
    assert answer.status_code == 403
    assert [u["username"] for u in admin.get("/api/users").json()] == ["ulises"]


def test_a_pin_reset_by_an_administrator_signs_that_person_out(admin):
    from fastapi.testclient import TestClient

    from app.main import app

    other = _add_user(admin, "other")
    their_browser = TestClient(app, base_url="http://localhost")
    _sign_in_as(their_browser, "other")
    assert their_browser.get("/api/auth/status").json()["user"]["username"] == "other"

    answer = admin.patch(f"/api/users/{other['id']}", json={"pin": "2222"}, headers=HEADERS)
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

    answer = sign_in(admin, 1, ADMIN_PIN)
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


def test_admin_dashboard_counts_watches_and_finishes(admin):
    from app.models import WatchProgress

    film = add_video("Film")
    other = _add_user(admin, "other")
    with SessionLocal() as db:
        now = datetime.now(UTC)
        for user_id, completed in ((1, True), (other["id"], False)):
            db.add(
                WatchProgress(
                    user_id=user_id, media_id=film, position_seconds=50.0, completed=completed, updated_at=now
                )
            )
        db.commit()
    stats = admin.get("/api/admin/analytics").json()
    assert stats["top_titles"] == [{"media_id": film, "title": "Film", "watches": 2, "completions": 1}]
    assert stats["requests"] == {"sent": 0, "pending": 0, "failed": 0, "available": 0}


@pytest.fixture
def fresh_profile_limit():
    """The Who's watching limit counts in memory; start each test from zero."""
    auth._public_profile_times.clear()
    yield
    auth._public_profile_times.clear()


def test_open_profiles_need_no_slow_hash(admin, fresh_profile_limit):
    # Only 2 slow hashes run at once, so adding open profiles mustn't use one.
    answer = admin.post("/api/auth/profiles", json={"display_name": "Guest"}, headers=HEADERS)
    assert answer.status_code == 201, answer.text
    with SessionLocal() as db:
        stored = db.scalar(select(User.password_hash).where(User.id == answer.json()["id"]))
    assert not stored.startswith("scrypt$")
    assert auth.verify_password("", stored) is False  # never matches anything
    assert sign_in(admin, answer.json()["id"]).status_code == 200  # still opens with a tap


def test_who_is_watching_limits_new_profiles(client, admin, fresh_profile_limit):
    admin.post("/api/auth/logout", headers=HEADERS)
    for n in range(auth.PUBLIC_PROFILES_PER_WINDOW):
        answer = client.post("/api/auth/profiles", json={"display_name": f"p{n}"}, headers=HEADERS)
        assert answer.status_code == 201, answer.text
    answer = client.post("/api/auth/profiles", json={"display_name": "one too many"}, headers=HEADERS)
    assert answer.status_code == 429


def test_there_is_a_ceiling_on_profiles(admin, monkeypatch, fresh_profile_limit):
    monkeypatch.setattr(auth, "MAX_PROFILES", 2)  # the administrator + one
    _add_user(admin, "second")
    assert admin.post("/api/users", json={"display_name": "third"}, headers=HEADERS).status_code == 409
    answer = admin.post("/api/auth/profiles", json={"display_name": "third"}, headers=HEADERS)
    assert answer.status_code == 409


def test_admin_dashboard_sees_a_page_playlist_and_skips_missing_files(admin):
    from app.models import LiveTvPlaylist, MediaItem

    add_video("Here")
    gone = add_video("Gone")
    with SessionLocal() as db:
        db.execute(update(MediaItem).where(MediaItem.id == gone).values(missing_since=datetime.now(UTC)))
        db.commit()
    stats = admin.get("/api/admin/analytics").json()
    assert stats["library"]["movies"] == 1
    assert stats["live_tv"]["configured"] is False
    with SessionLocal() as db:
        db.add(LiveTvPlaylist(id=1, kind="url", url="https://example.com/list.m3u", updated_at=datetime.now(UTC)))
        db.commit()
    assert admin.get("/api/admin/analytics").json()["live_tv"]["configured"] is True


def test_the_old_password_field_is_refused_not_ignored(admin):
    other = _add_user(admin, "other")
    for value in ("2222", None):
        answer = admin.patch(f"/api/users/{other['id']}", json={"password": value}, headers=HEADERS)
        assert answer.status_code == 422
