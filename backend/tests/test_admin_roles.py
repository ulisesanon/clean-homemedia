"""Administrator roles and approvals (CodeRabbit review of PR #32)."""

import threading
import time

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app import auth
from app.db import SessionLocal
from app.main import app
from app.models import User
from tests.conftest import ADMIN_PIN, FRONTEND_ORIGIN, sign_in

ORIGIN = {"Origin": FRONTEND_ORIGIN}


@pytest.fixture(autouse=True)
def forget_failures(empty_db):
    # Wrong tries are kept in the database, which empty_db starts empty.
    auth.forget_failures()
    auth._admin_unlocks.clear()
    yield
    auth._admin_unlocks.clear()


def _admins() -> list[int]:
    with SessionLocal() as db:
        return list(db.scalars(select(User.id).where(User.is_admin.is_(True)).order_by(User.id)))


def _kid_browser(admin) -> tuple[TestClient, int]:
    kid = admin.post("/api/users", json={"display_name": "Kid", "is_kid": True}, headers=ORIGIN).json()
    browser = TestClient(app, base_url="http://localhost")
    assert sign_in(browser, kid["id"]).status_code == 200
    return browser, kid["id"]


def test_a_reset_without_a_new_pin_removes_nothing(admin):
    adult = admin.post("/api/users", json={"display_name": "Ana", "pin": "1111"}, headers=ORIGIN).json()
    body = {"profile_id": adult["id"], "admin_profile_id": 1, "admin_pin": ADMIN_PIN}
    assert admin.post("/api/auth/reset-pin", json=body, headers=ORIGIN).status_code == 422
    assert sign_in(admin, adult["id"]).status_code == 401  # still has its PIN
    cleared = admin.post("/api/auth/reset-pin", json={**body, "clear_pin": True}, headers=ORIGIN)
    assert cleared.status_code == 200
    assert sign_in(admin, adult["id"]).status_code == 200


def test_an_ordinary_edit_never_demotes_an_administrator(admin):
    """Two admins from an older version: editing a name mustn't pick one."""
    other = admin.post("/api/users", json={"display_name": "Bo", "pin": "1111"}, headers=ORIGIN).json()
    with SessionLocal() as db:
        db.execute(update(User).where(User.id == other["id"]).values(is_admin=True))
        db.commit()
    third = admin.post("/api/users", json={"display_name": "Cy"}, headers=ORIGIN).json()
    assert admin.patch(f"/api/users/{third['id']}", json={"display_name": "Cyd"}, headers=ORIGIN).status_code == 200
    assert _admins() == [1, other["id"]]
    # The admin decides explicitly: a transfer leaves exactly one.
    assert admin.post(f"/api/users/{other['id']}/make-admin", headers=ORIGIN).status_code == 200
    assert _admins() == [other["id"]]


def test_a_former_admin_cannot_transfer(admin):
    """A request admitted while its actor was admin is re-checked under the lock."""
    bo = admin.post("/api/users", json={"display_name": "Bo", "pin": "1111"}, headers=ORIGIN).json()
    cy = admin.post("/api/users", json={"display_name": "Cy", "pin": "2222"}, headers=ORIGIN).json()
    with SessionLocal() as db:
        stale_actor = auth._snapshot(db.get(User, 1))  # read while still admin
        auth.transfer_admin(db, stale_actor, bo["id"])
    with SessionLocal() as db, pytest.raises(auth.AuthError) as refused:
        auth.transfer_admin(db, stale_actor, cy["id"])
    assert refused.value.status_code == 403
    assert _admins() == [bo["id"]]


def test_a_former_admin_cannot_edit_others(admin):
    """An edit admitted while its actor was admin (say, waiting behind a
    handoff) is refused once they've lost the role, and changes nothing."""
    bo = admin.post("/api/users", json={"display_name": "Bo", "pin": "1111"}, headers=ORIGIN).json()
    cy = admin.post("/api/users", json={"display_name": "Cy", "pin": "2222"}, headers=ORIGIN).json()
    with SessionLocal() as db:
        stale_actor = auth._snapshot(db.get(User, 1))
        auth.transfer_admin(db, stale_actor, bo["id"])
    with SessionLocal() as db, pytest.raises(auth.AuthError) as refused:
        auth.update_user(db, stale_actor, cy["id"], {"is_kid": True})
    assert refused.value.status_code == 403
    with SessionLocal() as db:
        cy_row = db.get(User, cy["id"])
        assert cy_row.is_kid is False and cy_row.uses_pin is True


def test_the_admin_cannot_be_made_a_kid(admin):
    answer = admin.patch("/api/users/1", json={"is_kid": True}, headers=ORIGIN)
    assert answer.status_code == 409
    assert _admins() == [1]


def test_a_kid_cannot_become_admin_through_a_stale_read(admin):
    bo = admin.post("/api/users", json={"display_name": "Bo", "pin": "1111"}, headers=ORIGIN).json()
    with SessionLocal() as db:
        actor = auth._snapshot(db.get(User, 1))
        db.get(User, bo["id"])  # the transfer's session saw an adult...
        with SessionLocal() as other:  # ...then someone made Bo a kid
            other.execute(update(User).where(User.id == bo["id"]).values(is_kid=True))
            other.commit()
        with pytest.raises(auth.AuthError) as refused:
            auth.transfer_admin(db, actor, bo["id"])
    assert refused.value.status_code == 409
    assert _admins() == [1]


def test_admin_search_needs_the_admin_pin(admin):
    kid, _ = _kid_browser(admin)
    body = {"admin_profile_id": 1, "pin": None}
    assert kid.post("/api/auth/admin-unlock", json=body, headers=ORIGIN).status_code == 401
    with SessionLocal() as db:
        db.execute(update(User).where(User.id == 1).values(uses_pin=False))
        db.commit()
    # An admin left without a PIN approves nothing.
    assert kid.post("/api/auth/admin-unlock", json=body, headers=ORIGIN).status_code == 409


def test_admin_search_ends_when_its_admin_changes(admin):
    kid, _ = _kid_browser(admin)
    unlock = {"admin_profile_id": 1, "pin": ADMIN_PIN}
    assert kid.post("/api/auth/admin-unlock", json=unlock, headers=ORIGIN).status_code == 200
    assert kid.get("/api/requests").status_code == 200
    assert kid.get("/api/auth/status").json()["admin_search_unlocked"] is True

    # The admin changes their PIN: the unlock they gave ends.
    changed = admin.post("/api/auth/password", json={"current_pin": ADMIN_PIN, "pin": "1357"}, headers=ORIGIN)
    assert changed.status_code == 200
    assert kid.get("/api/requests").status_code == 403

    # Unlocked again, then the admin hands over: it ends too.
    assert kid.post("/api/auth/admin-unlock", json={**unlock, "pin": "1357"}, headers=ORIGIN).status_code == 200
    assert kid.get("/api/requests").status_code == 200
    bo = admin.post("/api/users", json={"display_name": "Bo", "pin": "1111"}, headers=ORIGIN)
    assert bo.status_code in (200, 201), bo.text
    assert admin.post(f"/api/users/{bo.json()['id']}/make-admin", headers=ORIGIN).status_code == 200
    assert kid.get("/api/requests").status_code == 403
    assert kid.get("/api/auth/status").json()["admin_search_unlocked"] is False


def test_an_unlock_remembers_the_pin_it_was_checked_against(admin):
    """The fingerprint comes from the row whose PIN was checked: a PIN change
    right after the check still ends the unlock."""
    kid, kid_id = _kid_browser(admin)
    new_hash = auth.hash_password("9999")
    with SessionLocal() as db:
        kid_user = auth._snapshot(db.get(User, kid_id))
        real_commit = db.commit

        def commit_then_change_pin():
            # The PIN changes in the window right after the check's commit,
            # when a later read of the admin row would fetch the new hash.
            real_commit()
            with SessionLocal() as other:
                other.execute(update(User).where(User.id == 1).values(password_hash=new_hash))
                other.commit()

        db.commit = commit_then_change_pin
        token = auth.create_admin_unlock(db, kid_user, 1, ADMIN_PIN)
    with SessionLocal() as db:
        assert db.get(User, 1).password_hash == new_hash
        assert auth.admin_unlock_active(db, token, kid_user) is False


def test_a_reset_waits_for_the_admins_own_pin_change(admin, monkeypatch):
    """A reset approved with the old admin PIN can't land after the admin's own
    PIN change that was being saved at the same moment."""
    adult = admin.post("/api/users", json={"display_name": "Ana", "pin": "1111"}, headers=ORIGIN).json()
    result: dict = {}
    approved = threading.Event()
    real_lock_roles = auth._lock_admin_roles

    def lock_roles_then_signal(db):
        # Reached after the admin PIN was checked, just before the reset
        # reads the admin's row again.
        real_lock_roles(db)
        approved.set()

    monkeypatch.setattr(auth, "_lock_admin_roles", lock_roles_then_signal)

    def reset():
        with SessionLocal() as db:
            try:
                auth.reset_pin_with_admin(db, adult["id"], 1, ADMIN_PIN, "2222")
                result["status"] = 200
            except auth.AuthError as error:
                result["status"] = error.status_code

    new_hash = auth.hash_password("9999")
    with SessionLocal() as changing:  # the admin's PIN change, holding their row
        auth._locked_user(changing, 1)
        worker = threading.Thread(target=reset)
        worker.start()
        assert approved.wait(30)
        time.sleep(0.3)  # let the reset reach the row lock (it can only wait there)
        changing.execute(update(User).where(User.id == 1).values(password_hash=new_hash))
        changing.commit()
    worker.join(30)
    assert result["status"] == 403
    assert sign_in(admin, adult["id"], "1111").status_code == 200  # unchanged
