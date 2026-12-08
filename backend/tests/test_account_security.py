"""Changing your own PIN, and the wrong-PIN limit (auth.py)."""

import pytest

from app import auth
from tests.conftest import ADMIN_PIN, FRONTEND_ORIGIN, sign_in

ORIGIN = {"Origin": FRONTEND_ORIGIN}
NEW_PIN = "135790"


@pytest.fixture(autouse=True)
def forget_failures(empty_db):
    # Wrong tries are kept in the database, which empty_db starts empty.
    auth.forget_failures()
    yield


def _login(client, pin: str, profile_id: int = 1):
    return sign_in(client, profile_id, pin)


def _change(client, current: str | None, new: str = NEW_PIN, **extra):
    return client.post("/api/auth/password", json={"current_pin": current, "pin": new, **extra}, headers=ORIGIN)


def _add(client, name: str, **fields) -> dict:
    answer = client.post("/api/users", json={"display_name": name, "username": name, **fields}, headers=ORIGIN)
    assert answer.status_code == 201, answer.text
    return answer.json()


def test_own_pin_change_needs_the_current_pin(admin):
    assert _change(admin, None).status_code == 403
    assert _change(admin, "0000").status_code == 403
    assert admin.get("/api/auth/status").json()["user"]["username"] == "ulises"  # still signed in
    assert _login(admin, ADMIN_PIN).status_code == 200  # old PIN still works

    right = _change(admin, ADMIN_PIN)
    assert right.status_code == 200, right.text
    assert _login(admin, ADMIN_PIN).status_code == 401
    assert _login(admin, NEW_PIN).status_code == 200


def test_removing_your_own_pin_needs_it_too(admin):
    ana = _add(admin, "ana", pin="1111")
    assert sign_in(admin, ana["id"], "1111").status_code == 200
    body = {"current_pin": "0000", "clear_pin": True}
    assert admin.post("/api/auth/password", json=body, headers=ORIGIN).status_code == 403
    body = {"current_pin": "1111", "clear_pin": True}
    answer = admin.post("/api/auth/password", json=body, headers=ORIGIN)
    assert answer.status_code == 200
    assert answer.json()["uses_pin"] is False
    assert sign_in(admin, ana["id"]).status_code == 200  # opens with a tap now


def test_an_open_profile_sets_its_first_pin_without_one(admin):
    ana = _add(admin, "ana")  # no PIN: tap to enter
    assert ana["uses_pin"] is False
    assert sign_in(admin, ana["id"]).status_code == 200
    assert _change(admin, None).status_code == 200
    assert sign_in(admin, ana["id"]).status_code == 401
    assert sign_in(admin, ana["id"], NEW_PIN).status_code == 200


def test_a_pin_change_keeps_this_browser_signed_in_and_signs_out_others(admin):
    from fastapi.testclient import TestClient

    from app.main import app

    other = TestClient(app, base_url="http://localhost")
    assert _login(other, ADMIN_PIN).status_code == 200
    assert _change(admin, ADMIN_PIN).status_code == 200
    assert admin.get("/api/auth/status").json()["user"]["username"] == "ulises"
    assert other.get("/api/auth/status").json()["user"] is None


def test_kids_cannot_change_their_own_pin(admin):
    kid = _add(admin, "kid", is_kid=True, max_rating_level=2)
    assert sign_in(admin, kid["id"]).status_code == 200  # kids open with a tap
    assert _change(admin, None).status_code == 403
    body = {"current_pin": None, "clear_pin": True}
    assert admin.post("/api/auth/password", json=body, headers=ORIGIN).status_code == 403


def test_a_wrong_current_pin_changes_nothing_else(admin):
    assert _change(admin, "0000", display_name="New name").status_code == 403
    assert admin.get("/api/auth/status").json()["user"]["display_name"] == "ulises"


def test_display_name_alone_needs_no_pin(admin):
    answer = admin.post("/api/auth/password", json={"display_name": "Uli"}, headers=ORIGIN)
    assert answer.status_code == 200
    assert answer.json()["display_name"] == "Uli"


def test_guessing_the_current_pin_is_limited(admin):
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _change(admin, "0000").status_code == 403
    assert _change(admin, ADMIN_PIN).status_code == 429


def test_admins_cannot_skip_the_check_through_the_people_page(admin):
    answer = admin.patch("/api/users/1", json={"pin": NEW_PIN}, headers=ORIGIN)
    assert answer.status_code == 409
    assert admin.patch("/api/users/1", json={"clear_pin": True}, headers=ORIGIN).status_code == 409
    # Resetting someone else's PIN still works.
    other = _add(admin, "ana", pin="1111")
    assert admin.patch(f"/api/users/{other['id']}", json={"pin": "2222"}, headers=ORIGIN).status_code == 200


def test_a_strangers_guesses_do_not_lock_out_a_known_device(admin):
    from fastapi.testclient import TestClient

    from app.main import app

    # `admin` has signed in, so its browser holds a known-device cookie.
    assert admin.cookies.get(auth.DEVICE_COOKIE)
    stranger = TestClient(app, base_url="http://localhost")  # same address, no cookies
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _login(stranger, "0000").status_code == 401
    # Strangers are now locked out of this profile, even with the right PIN...
    assert _login(stranger, ADMIN_PIN).status_code == 429
    # ...but the owner's browser still signs in.
    assert _login(admin, ADMIN_PIN).status_code == 200


def test_a_known_device_has_its_own_limit(admin):
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _login(admin, "0000").status_code == 401
    assert _login(admin, ADMIN_PIN).status_code == 429


def test_a_known_device_cookie_only_counts_for_its_own_account(admin):
    ana = _add(admin, "ana", pin="1111")
    # The browser knows "ulises", not "ana": guesses at "ana" use the profile-wide limit.
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert sign_in(admin, ana["id"], "0000").status_code == 401
    assert sign_in(admin, ana["id"], "1111").status_code == 429


def test_every_pin_check_shares_one_count_per_profile(client, admin):
    """Signing in, Admin search unlock and resetting a PIN all check the
    administrator's PIN: together they allow MAX_FAILED_LOGINS guesses, not
    that many each."""
    from fastapi.testclient import TestClient

    from app.main import app

    kid = _add(admin, "kid", is_kid=True, max_rating_level=2)
    stranger = TestClient(app, base_url="http://localhost")
    assert sign_in(stranger, kid["id"]).status_code == 200
    third = auth.MAX_FAILED_LOGINS // 3
    for _ in range(third):
        assert _login(stranger, "0000").status_code == 401
    for _ in range(third):
        body = {"admin_profile_id": 1, "pin": "0000"}
        assert stranger.post("/api/auth/admin-unlock", json=body, headers=ORIGIN).status_code == 401
    for _ in range(auth.MAX_FAILED_LOGINS - 2 * third):
        body = {"profile_id": kid["id"], "admin_profile_id": 1, "admin_pin": "0000", "clear_pin": True}
        assert stranger.post("/api/auth/reset-pin", json=body, headers=ORIGIN).status_code == 401
    # The count is full: even the right PIN is refused everywhere now.
    assert _login(stranger, ADMIN_PIN).status_code == 429
    body = {"admin_profile_id": 1, "pin": ADMIN_PIN}
    assert stranger.post("/api/auth/admin-unlock", json=body, headers=ORIGIN).status_code == 429


def test_the_count_is_per_profile_not_per_address(admin):
    """Everyone behind Docker/Tailscale shares one address: one profile's
    wrong guesses must not lock out another profile."""
    from fastapi.testclient import TestClient

    from app.main import app

    ana = _add(admin, "ana", pin="1111")
    stranger = TestClient(app, base_url="http://localhost")
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert sign_in(stranger, ana["id"], "0000").status_code == 401
    assert _login(stranger, ADMIN_PIN).status_code == 200


def test_one_browser_remembers_several_accounts(admin):
    ana = _add(admin, "ana", pin="1111")
    assert sign_in(admin, ana["id"], "1111").status_code == 200
    assert len(admin.cookies.get(auth.DEVICE_COOKIE).split(".")) == 2
    # Signing in again doesn't add a second entry for the same account.
    assert _login(admin, ADMIN_PIN).status_code == 200
    assert len(admin.cookies.get(auth.DEVICE_COOKIE).split(".")) == 2


def test_a_pin_change_forgets_other_known_devices(admin):
    from fastapi.testclient import TestClient

    from app.main import app

    # Another browser that had signed in before (it holds a copy of the old cookie).
    old_browser = TestClient(app, base_url="http://localhost")
    old_browser.cookies.set(auth.DEVICE_COOKIE, admin.cookies.get(auth.DEVICE_COOKIE), path="/api/auth")
    assert _change(admin, ADMIN_PIN).status_code == 200
    # Its cookie no longer counts: the profile-wide limit applies to it...
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _login(old_browser, "0000").status_code == 401
    assert _login(old_browser, NEW_PIN).status_code == 429
    # ...while the browser that changed the PIN got a fresh one.
    assert _login(admin, NEW_PIN).status_code == 200


def test_a_known_device_sign_in_renews_its_cookie(admin):
    before = admin.cookies.get(auth.DEVICE_COOKIE)
    answer = _login(admin, ADMIN_PIN)
    assert auth.DEVICE_COOKIE in answer.headers.get("set-cookie", "")  # sent again: a new year
    assert admin.cookies.get(auth.DEVICE_COOKIE) == before  # no second entry


def test_a_pin_change_drops_this_accounts_old_token(admin):
    old = admin.cookies.get(auth.DEVICE_COOKIE)
    _change(admin, ADMIN_PIN)
    tokens = admin.cookies.get(auth.DEVICE_COOKIE).split(".")
    assert len(tokens) == 1 and tokens[0] != old


def test_name_and_pin_are_saved_together(admin):
    answer = _change(admin, ADMIN_PIN, display_name="Uli")
    assert answer.status_code == 200
    assert answer.json()["display_name"] == "Uli"


def test_setup_is_not_blocked_by_earlier_guesses(client):
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _login(client, "0000").status_code == 401  # profile 1 doesn't exist yet
    answer = client.post(
        "/api/auth/setup",
        json={"username": "ulises", "pin": ADMIN_PIN, "setup_code": auth.SETUP_CODE},
        headers=ORIGIN,
    )
    assert answer.status_code == 201, answer.text
    assert client.get("/api/auth/status").json()["user"]["username"] == "ulises"


def test_a_pin_change_waits_for_a_reset_in_progress_and_checks_the_new_pin(admin):
    """A reset that's saving when someone changes their own PIN goes first;
    the change then checks against the reset PIN, so it can't undo it."""
    import threading

    from app.db import SessionLocal

    reset = SessionLocal()
    row = auth._locked_user(reset, 1)
    row.password_hash = auth.hash_password("9999")
    answers = []
    change = threading.Thread(target=lambda: answers.append(_change(admin, ADMIN_PIN)))
    change.start()
    change.join(1.0)
    assert change.is_alive()  # waiting for the reset's lock
    reset.commit()
    reset.close()
    change.join(10)
    assert answers[0].status_code == 403  # the old PIN no longer counts
    assert _login(admin, "9999").status_code == 200


def test_a_sign_in_that_checked_the_old_pin_is_refused_after_a_change(admin, monkeypatch):
    """A sign-in whose PIN check finished just before a change was saved
    must not leave a session or known device behind."""
    from fastapi.testclient import TestClient

    from app.db import SessionLocal
    from app.main import app

    real_verify = auth.verify_password

    def verify_then_change(password, stored):
        ok = real_verify(password, stored)
        # The owner changes the PIN right after this check.
        other = SessionLocal()
        row = auth._locked_user(other, 1)  # ulises, the first account
        row.password_hash = auth.hash_password("9999")
        other.commit()
        other.close()
        return ok

    stranger = TestClient(app, base_url="http://localhost")
    monkeypatch.setattr(auth, "verify_password", verify_then_change)
    assert _login(stranger, ADMIN_PIN).status_code == 401
    monkeypatch.setattr(auth, "verify_password", real_verify)
    assert stranger.cookies.get(auth.DEVICE_COOKIE) is None


def test_someone_made_a_kid_meanwhile_cannot_change_their_pin(admin):
    """The kid check uses the account as it is when the change is saved."""
    from app.db import SessionLocal
    from app.models import User

    db = SessionLocal()
    db.get(User, 1).is_kid = True  # ulises (id 1); the signed-in snapshot still says adult
    db.commit()
    db.close()
    assert _change(admin, ADMIN_PIN).status_code == 403


def _tries(start, count: int, every_seconds: float = 1.0) -> list:
    from datetime import timedelta

    return [start + timedelta(seconds=n * every_seconds) for n in range(count)]


def test_lockouts_grow_longer_each_time():
    from datetime import UTC, datetime, timedelta

    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    first = _tries(t0, auth.MAX_FAILED_LOGINS)
    assert auth._lock_end(first) == first[-1] + timedelta(minutes=15)
    # Right after the first lockout ends, ten more: an hour this time...
    second = _tries(first[-1] + timedelta(minutes=15), auth.MAX_FAILED_LOGINS)
    assert auth._lock_end(first + second) == second[-1] + timedelta(hours=1)
    # ...then a day, and a day from then on while they keep coming.
    third = _tries(second[-1] + timedelta(hours=1), auth.MAX_FAILED_LOGINS)
    assert auth._lock_end(first + second + third) == third[-1] + timedelta(days=1)
    fourth = _tries(third[-1] + timedelta(days=1), auth.MAX_FAILED_LOGINS)
    assert auth._lock_end(first + second + third + fourth) == fourth[-1] + timedelta(days=1)


def test_occasional_typos_never_lock_and_old_lockouts_are_forgotten():
    from datetime import UTC, datetime, timedelta

    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    # A wrong PIN every 20 minutes for most of a day: never 10 within 15
    # minutes, and fewer than the daily limit.
    assert auth._lock_end(_tries(t0, auth.MAX_FAILED_PER_DAY - 1, every_seconds=20 * 60)) is None
    # A lockout more than a week ago doesn't make a new one longer.
    old = _tries(t0, auth.MAX_FAILED_LOGINS)
    new = _tries(t0 + auth.LOCKOUT_MEMORY + timedelta(hours=1), auth.MAX_FAILED_LOGINS)
    assert auth._lock_end(old + new) == new[-1] + timedelta(minutes=15)


def test_a_lockout_survives_a_restart_and_says_how_long(client, admin):
    stranger = client
    stranger.post("/api/auth/logout", headers=ORIGIN)
    stranger.cookies.clear()  # no known-device cookie: the account's shared count
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert _login(stranger, "0000").status_code == 401
    # The count lives in the database, not in the backend's memory.
    from sqlalchemy import func, select

    from app.db import SessionLocal
    from app.models import SignInFailure

    with SessionLocal() as db:
        assert db.scalar(select(func.count()).select_from(SignInFailure)) == auth.MAX_FAILED_LOGINS
    answer = _login(stranger, ADMIN_PIN)
    assert answer.status_code == 429
    assert "15 minutes" in answer.json()["detail"]


def test_guesses_at_made_up_profiles_share_one_count(client, admin):
    client.post("/api/auth/logout", headers=ORIGIN)
    client.cookies.clear()
    for profile_id in range(1000, 1000 + auth.MAX_FAILED_LOGINS):
        assert _login(client, "0000", profile_id=profile_id).status_code == 401
    assert _login(client, "0000", profile_id=5000).status_code == 429
    assert _login(client, ADMIN_PIN).status_code == 200  # the real account isn't locked


def test_slow_steady_guessing_is_caught_by_the_daily_limit():
    from datetime import UTC, datetime, timedelta

    t0 = datetime(2026, 12, 1, tzinfo=UTC)
    # 9 wrong PINs every 15 minutes and a second never make 10 in a window...
    paced = [t0 + timedelta(seconds=n // 9 * 901 + n % 9) for n in range(auth.MAX_FAILED_PER_DAY)]
    assert auth._lock_end(paced[:-1]) is None
    # ...but the 30th in a day starts a lockout.
    assert auth._lock_end(paced) == paced[-1] + timedelta(minutes=15)


def test_a_new_setup_code_after_a_restart_starts_a_fresh_count(client, monkeypatch):
    wrong = {"setup_code": "WRONG", "pin": "1234"}
    for _ in range(auth.MAX_FAILED_LOGINS):
        assert client.post("/api/auth/setup", json=wrong, headers=ORIGIN).status_code == 403
    assert client.post("/api/auth/setup", json=wrong, headers=ORIGIN).status_code == 429
    monkeypatch.setattr(auth, "SETUP_CODE", "NEWCODE2")  # what a restart does
    answer = client.post("/api/auth/setup", json={"setup_code": "NEWCODE2", "pin": "1234"}, headers=ORIGIN)
    assert answer.status_code == 201, answer.text


def test_a_wrong_admin_pin_on_reset_takes_no_lock_and_one_connection(client, admin):
    # Many wrong guesses in a row each give a clear answer (no pool stall),
    # and the right PIN still works for a reset afterwards.
    kid = admin.post("/api/users", json={"display_name": "kid", "is_kid": True}, headers=ORIGIN).json()
    body = {"profile_id": kid["id"], "admin_profile_id": 1, "admin_pin": "0000", "clear_pin": True}
    for _ in range(3):
        assert client.post("/api/auth/reset-pin", json=body, headers=ORIGIN).status_code == 401
    body["admin_pin"] = ADMIN_PIN
    assert client.post("/api/auth/reset-pin", json=body, headers=ORIGIN).status_code == 200


def test_one_guess_per_count_at_a_time(admin):
    """A guess that finds another one for the same count being checked is
    turned away at once, so a burst can't all read the same count."""
    from fastapi.testclient import TestClient
    from sqlalchemy import text

    from app.db import SessionLocal
    from app.main import app

    stranger = TestClient(app, base_url="http://localhost")  # no known-device cookie
    with SessionLocal() as other:  # another guess for profile 1 is being checked
        other.execute(
            text("SELECT pg_advisory_xact_lock(:space, hashtext(:key))"),
            {"space": auth._FAILURE_LOCK_SPACE, "key": auth._key_text(("account", "1"))},
        )
        answer = _login(stranger, "0000")
        assert answer.status_code == 429
    assert _login(stranger, "0000").status_code == 401  # its turn now: counted as wrong
