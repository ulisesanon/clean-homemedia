"""Account rules that need no database (auth.py)."""

import pytest

from app import auth
from app.auth import AuthError, CurrentUser


def test_usernames_are_lower_cased_and_checked():
    assert auth.normalize_username("  Ulises ") == "ulises"
    for bad in ["a", "has space", "x" * 51, "emoji😀"]:
        with pytest.raises(AuthError) as error:
            auth.normalize_username(bad)
        assert error.value.status_code == 422


def test_passwords_must_be_long_enough():
    with pytest.raises(AuthError):
        auth.check_new_password("short")
    auth.check_new_password("long enough password")


def test_password_hashes_verify_and_never_store_the_password():
    stored = auth.hash_password("correct horse battery")
    assert "correct horse battery" not in stored
    assert auth.verify_password("correct horse battery", stored)
    assert not auth.verify_password("wrong", stored)
    # Two hashes of the same password differ (a fresh salt each time).
    assert auth.hash_password("correct horse battery") != stored


def _user(is_kid: bool, level: int) -> CurrentUser:
    return CurrentUser(id=1, username="u", display_name="U", is_admin=False, is_kid=is_kid, max_rating_level=level)


def test_kids_lock_hides_unknown_and_higher_ratings():
    kid = _user(True, 2)
    assert auth.may_view(kid, "G")
    assert auth.may_view(kid, "PG")
    assert not auth.may_view(kid, "PG-13")
    assert not auth.may_view(kid, None)  # unknown rating: hidden from kids
    assert not auth.may_view(kid, "made-up")
    adult = _user(False, 4)
    assert auth.may_view(adult, None)
    assert auth.may_view(adult, "TV-MA")
