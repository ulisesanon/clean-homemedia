"""Upgrading from passwords to PINs (db._add_missing_columns, auth.py):
accounts from before keep their password; none becomes tap-to-open."""

from datetime import UTC, datetime

import pytest
from sqlalchemy import text

from app import auth, db
from tests.conftest import FRONTEND_ORIGIN, sign_in

ORIGIN = {"Origin": FRONTEND_ORIGIN}


@pytest.fixture(autouse=True)
def forget_failures(empty_db):
    # Wrong tries are kept in the database, which empty_db starts empty.
    auth.forget_failures()
    yield


@pytest.fixture
def old_accounts(client):
    """A database from before PINs: a users table without the PIN columns,
    holding an administrator and a kid who sign in with passwords."""
    now = datetime.now(UTC)
    with db.engine.begin() as connection:
        connection.execute(text("ALTER TABLE users DROP COLUMN uses_pin, DROP COLUMN password_login"))
        for name, password, is_admin, is_kid in (
            ("ulises", "correct horse battery", True, False),
            ("kid", "kid password 1", False, True),
        ):
            connection.execute(
                text(
                    "INSERT INTO users (username, display_name, password_hash, is_admin, is_kid, max_rating_level,"
                    " created_at) VALUES (:u, :u, :h, :a, :k, :r, :t)"
                ),
                {
                    "u": name,
                    "h": auth.hash_password(password),
                    "a": is_admin,
                    "k": is_kid,
                    "r": 2 if is_kid else 4,
                    "t": now,
                },
            )
    db._add_missing_columns()  # what the backend does at start-up
    return client


def test_old_accounts_still_ask_for_their_password(old_accounts):
    tiles = {p["display_name"]: p for p in old_accounts.get("/api/auth/profiles").json()["profiles"]}
    assert tiles["ulises"]["uses_pin"] is True and tiles["ulises"]["password_login"] is True
    assert tiles["kid"]["uses_pin"] is True and tiles["kid"]["password_login"] is True
    for profile in tiles.values():
        assert sign_in(old_accounts, profile["id"]).status_code == 401  # a tap doesn't open it
        assert sign_in(old_accounts, profile["id"], password="wrong one").status_code == 401
    assert sign_in(old_accounts, tiles["kid"]["id"], password="kid password 1").status_code == 200
    assert sign_in(old_accounts, tiles["ulises"]["id"], password="correct horse battery").status_code == 200
    assert old_accounts.get("/api/auth/status").json()["user"]["is_admin"] is True


def test_starting_again_changes_nothing(old_accounts):
    db._add_missing_columns()
    tiles = old_accounts.get("/api/auth/profiles").json()["profiles"]
    assert all(p["uses_pin"] and p["password_login"] for p in tiles)


def test_setting_a_pin_replaces_the_old_password(old_accounts):
    admin_id = next(p["id"] for p in old_accounts.get("/api/auth/profiles").json()["profiles"] if p["is_admin"])
    assert sign_in(old_accounts, admin_id, password="correct horse battery").status_code == 200
    body = {"current_pin": "correct horse battery", "pin": "2468"}
    answer = old_accounts.post("/api/auth/password", json=body, headers=ORIGIN)
    assert answer.status_code == 200, answer.text
    assert answer.json()["password_login"] is False
    assert sign_in(old_accounts, admin_id, password="correct horse battery").status_code == 401
    assert sign_in(old_accounts, admin_id, "2468").status_code == 200


def test_editing_an_old_kid_account_keeps_its_password_until_removed(old_accounts):
    tiles = {p["display_name"]: p for p in old_accounts.get("/api/auth/profiles").json()["profiles"]}
    sign_in(old_accounts, tiles["ulises"]["id"], password="correct horse battery")
    kid_id = tiles["kid"]["id"]
    renamed = old_accounts.patch(f"/api/users/{kid_id}", json={"display_name": "Kiddo"}, headers=ORIGIN).json()
    assert renamed["uses_pin"] is True  # still asks for the password
    cleared = old_accounts.patch(f"/api/users/{kid_id}", json={"clear_pin": True}, headers=ORIGIN).json()
    assert cleared["uses_pin"] is False and cleared["password_login"] is False
    assert sign_in(old_accounts, kid_id).status_code == 200  # tap to enter now


def test_new_profiles_are_not_marked_as_old_passwords(admin):
    answer = admin.post("/api/users", json={"display_name": "Ana", "pin": "1111"}, headers=ORIGIN).json()
    assert answer["uses_pin"] is True and answer["password_login"] is False
