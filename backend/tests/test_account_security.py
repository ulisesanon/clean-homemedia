"""Changing your own password, and the wrong-password limit (auth.py)."""

import pytest

from app import auth
from tests.conftest import FRONTEND_ORIGIN

ORIGIN = {"Origin": FRONTEND_ORIGIN}
PASSWORD = "correct horse battery"


@pytest.fixture(autouse=True)
def forget_failures():
    auth._failures.clear()
    yield
    auth._failures.clear()


def _login(client, password: str, username: str = "ulises"):
    return client.post("/api/auth/login", json={"username": username, "password": password}, headers=ORIGIN)


def test_own_password_change_needs_the_current_password(admin):
    no_current = admin.post("/api/auth/password", json={"password": "a brand new pass"}, headers=ORIGIN)
    assert no_current.status_code == 422
    wrong = admin.post(
        "/api/auth/password", json={"current_password": "nope", "password": "a brand new pass"}, headers=ORIGIN
    )
    assert wrong.status_code == 403
    assert admin.get("/api/auth/status").json()["user"]["username"] == "ulises"  # still signed in
    assert _login(admin, PASSWORD).status_code == 200  # old password still works

    right = admin.post(
        "/api/auth/password", json={"current_password": PASSWORD, "password": "a brand new pass"}, headers=ORIGIN
    )
    assert right.status_code == 200, right.text
    assert _login(admin, PASSWORD).status_code == 401
    assert _login(admin, "a brand new pass").status_code == 200


def test_a_password_change_keeps_this_browser_signed_in_and_signs_out_others(admin):
    from fastapi.testclient import TestClient

    from app.main import app

    other = TestClient(app, base_url="http://localhost")
    assert _login(other, PASSWORD).status_code == 200
    answer = admin.post(
        "/api/auth/password", json={"current_password": PASSWORD, "password": "a brand new pass"}, headers=ORIGIN
    )
    assert answer.status_code == 200
    assert admin.get("/api/auth/status").json()["user"]["username"] == "ulises"
    assert other.get("/api/auth/status").json()["user"] is None


def test_kids_cannot_change_their_own_password(admin):
    from fastapi.testclient import TestClient

    from app.main import app

    body = {"username": "kid", "password": "kid password 1", "is_kid": True, "max_rating_level": 2}
    assert admin.post("/api/users", json=body, headers=ORIGIN).status_code == 201
    kid = TestClient(app, base_url="http://localhost")
    assert _login(kid, "kid password 1", "kid").status_code == 200
    change = {"current_password": "kid password 1", "password": "kid password 2"}
    assert kid.post("/api/auth/password", json=change, headers=ORIGIN).status_code == 403
    assert _login(kid, "kid password 1", "kid").status_code == 200  # unchanged


def test_a_wrong_current_password_changes_nothing_else(admin):
    answer = admin.post(
        "/api/auth/password",
        json={"display_name": "New name", "current_password": "nope", "password": "a brand new pass"},
        headers=ORIGIN,
    )
    assert answer.status_code == 403
    assert admin.get("/api/auth/status").json()["user"]["display_name"] == "ulises"


def test_display_name_alone_needs_no_password(admin):
    answer = admin.post("/api/auth/password", json={"display_name": "Uli"}, headers=ORIGIN)
    assert answer.status_code == 200
    assert answer.json()["display_name"] == "Uli"


def test_guessing_the_current_password_is_limited(admin):
    for _ in range(auth.MAX_FAILED_LOGINS):
        body = {"current_password": "nope", "password": "a brand new pass"}
        assert admin.post("/api/auth/password", json=body, headers=ORIGIN).status_code == 403
    body = {"current_password": PASSWORD, "password": "a brand new pass"}
    assert admin.post("/api/auth/password", json=body, headers=ORIGIN).status_code == 429


def test_admins_cannot_skip_the_check_through_the_people_page(admin):
    me = admin.get("/api/auth/status").json()["user"]["id"]
    answer = admin.patch(f"/api/users/{me}", json={"password": "a brand new pass"}, headers=ORIGIN)
    assert answer.status_code == 409
    # Resetting someone else's password still works.
    other = admin.post("/api/users", json={"username": "ana", "password": "ana password 1"}, headers=ORIGIN).json()
    assert (
        admin.patch(f"/api/users/{other['id']}", json={"password": "ana password 2"}, headers=ORIGIN).status_code == 200
    )


def test_a_strangers_guesses_do_not_lock_out_a_known_device(admin):
    from fastapi.testclient import TestClient

    from app.main import app

    # `admin` has signed in, so its browser holds a known-device cookie.
    assert admin.cookies.get(auth.DEVICE_COOKIE)
    stranger = TestClient(app, base_url="http://localhost")  # same address, no cookies
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _login(stranger, "guess").status_code == 401
    # Strangers are now locked out of this account, even with the right password...
    assert _login(stranger, PASSWORD).status_code == 429
    # ...but the owner's browser still signs in.
    assert _login(admin, PASSWORD).status_code == 200


def test_a_known_device_has_its_own_limit(admin):
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _login(admin, "typo").status_code == 401
    assert _login(admin, PASSWORD).status_code == 429


def test_a_known_device_cookie_only_counts_for_its_own_account(admin):
    admin.post("/api/users", json={"username": "ana", "password": "ana password 1"}, headers=ORIGIN)
    # The browser knows "ulises", not "ana": guesses at "ana" use the account-wide limit.
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _login(admin, "guess", "ana").status_code == 401
    assert _login(admin, "ana password 1", "ana").status_code == 429


def test_one_browser_remembers_several_accounts(admin):
    admin.post("/api/users", json={"username": "ana", "password": "ana password 1"}, headers=ORIGIN)
    assert _login(admin, "ana password 1", "ana").status_code == 200
    assert len(admin.cookies.get(auth.DEVICE_COOKIE).split(".")) == 2
    # Signing in again doesn't add a second entry for the same account.
    assert _login(admin, PASSWORD).status_code == 200
    assert len(admin.cookies.get(auth.DEVICE_COOKIE).split(".")) == 2


def test_a_password_change_forgets_other_known_devices(admin):
    from fastapi.testclient import TestClient

    from app.main import app

    # Another browser that had signed in before (it holds a copy of the old cookie).
    old_browser = TestClient(app, base_url="http://localhost")
    old_browser.cookies.set(auth.DEVICE_COOKIE, admin.cookies.get(auth.DEVICE_COOKIE), path="/api/auth")
    admin.post(
        "/api/auth/password", json={"current_password": PASSWORD, "password": "a brand new pass"}, headers=ORIGIN
    )
    # Its cookie no longer counts: the account-wide limit applies to it...
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _login(old_browser, "guess").status_code == 401
    assert _login(old_browser, "a brand new pass").status_code == 429
    # ...while the browser that changed the password got a fresh one.
    assert _login(admin, "a brand new pass").status_code == 200


def test_a_known_device_sign_in_renews_its_cookie(admin):
    before = admin.cookies.get(auth.DEVICE_COOKIE)
    answer = _login(admin, PASSWORD)
    assert auth.DEVICE_COOKIE in answer.headers.get("set-cookie", "")  # sent again: a new year
    assert admin.cookies.get(auth.DEVICE_COOKIE) == before  # no second entry


def test_a_password_change_drops_this_accounts_old_token(admin):
    old = admin.cookies.get(auth.DEVICE_COOKIE)
    admin.post(
        "/api/auth/password", json={"current_password": PASSWORD, "password": "a brand new pass"}, headers=ORIGIN
    )
    tokens = admin.cookies.get(auth.DEVICE_COOKIE).split(".")
    assert len(tokens) == 1 and tokens[0] != old


def test_name_and_password_are_saved_together(admin):
    body = {"display_name": "Uli", "current_password": PASSWORD, "password": "a brand new pass"}
    answer = admin.post("/api/auth/password", json=body, headers=ORIGIN)
    assert answer.status_code == 200
    assert answer.json()["display_name"] == "Uli"


def test_setup_is_not_blocked_by_earlier_guesses_at_the_name(client):
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _login(client, "guess").status_code == 401  # "ulises" doesn't exist yet
    answer = client.post(
        "/api/auth/setup",
        json={"username": "ulises", "password": PASSWORD, "setup_code": auth.SETUP_CODE},
        headers=ORIGIN,
    )
    assert answer.status_code == 201, answer.text
    assert client.get("/api/auth/status").json()["user"]["username"] == "ulises"


def test_a_password_change_waits_for_a_reset_in_progress_and_checks_the_new_password(admin):
    """A reset that's saving when someone changes their own password goes first;
    the change then checks against the reset password, so it can't undo it."""
    import threading

    from app.db import SessionLocal

    reset = SessionLocal()
    row = auth._locked_user(reset, admin.get("/api/auth/status").json()["user"]["id"])
    row.password_hash = auth.hash_password("reset by admin")
    answers = []
    body = {"current_password": PASSWORD, "password": "a brand new pass"}
    change = threading.Thread(
        target=lambda: answers.append(admin.post("/api/auth/password", json=body, headers=ORIGIN))
    )
    change.start()
    change.join(1.0)
    assert change.is_alive()  # waiting for the reset's lock
    reset.commit()
    reset.close()
    change.join(10)
    assert answers[0].status_code == 403  # the old password no longer counts
    assert _login(admin, "reset by admin").status_code == 200


def test_a_sign_in_that_checked_the_old_password_is_refused_after_a_change(admin, monkeypatch):
    """A sign-in whose password check finished just before a change was saved
    must not leave a session or known device behind."""
    from fastapi.testclient import TestClient

    from app.db import SessionLocal
    from app.main import app

    real_verify = auth.verify_password

    def verify_then_change(password, stored):
        ok = real_verify(password, stored)
        # The owner changes the password right after this check.
        other = SessionLocal()
        row = auth._locked_user(other, 1)  # ulises, the first account
        row.password_hash = auth.hash_password("changed meanwhile")
        other.commit()
        other.close()
        return ok

    stranger = TestClient(app, base_url="http://localhost")
    monkeypatch.setattr(auth, "verify_password", verify_then_change)
    assert _login(stranger, PASSWORD).status_code == 401
    monkeypatch.setattr(auth, "verify_password", real_verify)
    assert stranger.cookies.get(auth.DEVICE_COOKIE) is None


def test_someone_made_a_kid_meanwhile_cannot_change_their_password(admin):
    """The kid check uses the account as it is when the change is saved."""
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    db.get(User, 1).is_kid = True  # ulises (id 1); the signed-in snapshot still says adult
    db.commit()
    db.close()
    body = {"current_password": PASSWORD, "password": "a brand new pass"}
    answer = admin.post("/api/auth/password", json=body, headers=ORIGIN)
    assert answer.status_code == 403
