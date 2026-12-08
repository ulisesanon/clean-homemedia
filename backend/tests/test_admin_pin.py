"""The administrator's profile always has a PIN (Ulises, 2026-12-07)."""

import pytest
from sqlalchemy import update

from app import auth
from app.db import SessionLocal
from app.models import User
from tests.conftest import ADMIN_PIN, FRONTEND_ORIGIN, sign_in

ORIGIN = {"Origin": FRONTEND_ORIGIN}


@pytest.fixture(autouse=True)
def forget_failures(empty_db):
    # Wrong tries are kept in the database, which empty_db starts empty.
    auth.forget_failures()
    yield


def test_the_first_account_needs_a_pin(client):
    body = {"display_name": "Ulises", "setup_code": auth.SETUP_CODE}
    assert client.post("/api/auth/setup", json=body, headers=ORIGIN).status_code == 422
    assert client.get("/api/auth/status").json()["needs_setup"] is True
    answer = client.post("/api/auth/setup", json={**body, "pin": "2468"}, headers=ORIGIN)
    assert answer.status_code == 201, answer.text
    assert answer.json()["user"]["uses_pin"] is True


def test_the_admin_pin_can_be_changed_but_not_removed(admin):
    body = {"current_pin": ADMIN_PIN, "clear_pin": True}
    assert admin.post("/api/auth/password", json=body, headers=ORIGIN).status_code == 409
    kid = admin.post("/api/users", json={"display_name": "kid", "is_kid": True}, headers=ORIGIN).json()
    reset = {"profile_id": 1, "admin_profile_id": 1, "admin_pin": ADMIN_PIN, "clear_pin": True}
    assert admin.post("/api/auth/reset-pin", json=reset, headers=ORIGIN).status_code == 409
    assert sign_in(admin, 1).status_code == 401  # still asks for the PIN
    assert sign_in(admin, 1, ADMIN_PIN).status_code == 200
    changed = admin.post("/api/auth/password", json={"current_pin": ADMIN_PIN, "pin": "1357"}, headers=ORIGIN)
    assert changed.status_code == 200
    assert kid["uses_pin"] is False  # other profiles may still be open


def test_only_a_profile_with_a_pin_can_become_admin(admin):
    open_adult = admin.post("/api/users", json={"display_name": "Ana"}, headers=ORIGIN).json()
    answer = admin.post(f"/api/users/{open_adult['id']}/make-admin", headers=ORIGIN)
    assert answer.status_code == 409
    with_pin = admin.post("/api/users", json={"display_name": "Bo", "pin": "1111"}, headers=ORIGIN).json()
    assert admin.post(f"/api/users/{with_pin['id']}/make-admin", headers=ORIGIN).status_code == 200


def test_an_admin_without_a_pin_sets_one_with_the_setup_code(admin):
    """An admin left open by an early test version can't be opened with a tap."""
    from fastapi.testclient import TestClient

    from app.main import app

    with SessionLocal() as db:
        db.execute(update(User).where(User.id == 1).values(uses_pin=False))
        db.commit()
    browser = TestClient(app, base_url="http://localhost")
    assert sign_in(browser, 1).status_code == 409
    body = {"admin_profile_id": 1, "setup_code": "WRONGCODE", "pin": "8642"}
    assert browser.post("/api/auth/admin-pin", json=body, headers=ORIGIN).status_code == 403
    body["setup_code"] = auth.SETUP_CODE
    answer = browser.post("/api/auth/admin-pin", json=body, headers=ORIGIN)
    assert answer.status_code == 200, answer.text
    assert browser.get("/api/auth/status").json()["user"]["is_admin"] is True
    # Once it has a PIN, the setup code can't replace it.
    assert browser.post("/api/auth/admin-pin", json=body, headers=ORIGIN).status_code == 409
    assert sign_in(browser, 1, "8642").status_code == 200
