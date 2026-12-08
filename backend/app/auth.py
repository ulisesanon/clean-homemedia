"""Sign-in, profiles (one account per person) and the kids' lock.

How it works:

- First start: there are no accounts yet, so the web page asks you to create
  the first one (the administrator) with a 4- or 6-digit PIN. After that,
  that setup page is gone for good.
- Signing in: pick a profile (HBO Max–style tiles), enter the PIN. The server
  checks the PIN and gives the browser a long random "session token" in a
  cookie. The cookie is HttpOnly and SameSite=Lax. Only a hash of the token
  is stored.
- PINs: never stored. Only a scrypt hash is kept (OWASP settings). Wrong
  guesses are slowed: after 10 failures in 15 minutes, that profile has to
  wait 15 minutes; each further lockout within a week lasts longer (1 hour,
  then 1 day). Counted per profile and kept in the database (see
  MAX_FAILED_LOGINS and LOCKOUT_STEPS).
- Accounts from before PINs keep their password (password_login): their tile
  asks for it until someone sets a PIN. Upgrading never opens an account.
- Profiles: every person has their own account, with their own watch
  progress, "watched" marks and hidden videos. The administrator adds and
  removes people.
- Kids' lock: a kid account only sees titles whose age rating is at or below
  its level. Titles without a known rating are hidden from kids. Kids also
  can't use Live TV. Admin search on a kids' profile needs an administrator's
  PIN (separate short-lived unlock cookie); unlocking does not sign the kid out.
"""

import base64
import hashlib
import hmac
import re
import secrets
import threading
import time
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.orm import Session

from app.db import SessionLocal
from app.models import KnownDevice, SignInFailure, User, UserSession, WatchProgress

SESSION_COOKIE = "hm_session"
SESSION_LIFETIME = timedelta(days=30)
ADMIN_UNLOCK_COOKIE = "hm_admin_unlock"
ADMIN_UNLOCK_LIFETIME = timedelta(minutes=30)
# A browser that signed in once stays "known" to that account this long
# (renewed at each sign-in). See _failure_key().
DEVICE_COOKIE = "hm_devices"
DEVICE_LIFETIME = timedelta(days=365)
MAX_DEVICE_TOKENS = 10  # accounts remembered per browser (a shared TV has several)

USERNAME_PATTERN = re.compile(r"^[a-z0-9._-]{2,50}$")
PIN_PATTERN = re.compile(r"^(\d{4}|\d{6})$")
# Kept for hashing buffer bounds (PIN is short; legacy hashes may be longer inputs).
PASSWORD_MAX_LENGTH = 256

# Tile colours for the profile picker (stable per profile id).
AVATAR_COLORS = (
    "#E85D4C",
    "#F0A202",
    "#2BB673",
    "#4C6EF5",
    "#B197FC",
    "#22B8CF",
    "#F76707",
    "#E64980",
)

# scrypt settings recommended by OWASP's Password Storage Cheat Sheet
# (N=2^17, r=8, p=1): about 128 MB of memory and a fraction of a second per
# check, which makes guessing PINs from a stolen database very slow.
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**17, 8, 1
_SCRYPT_MAXMEM = 256 * 1024 * 1024
_hash_slots = threading.BoundedSemaphore(2)
HASH_WAIT_SECONDS = 2


class _HashSlot:
    def __enter__(self):
        if not _hash_slots.acquire(timeout=HASH_WAIT_SECONDS):
            raise AuthError(429, "Too many sign-ins at once. Try again in a moment.")

    def __exit__(self, *_exc):
        _hash_slots.release()


# Throttling: at most this many wrong PINs (or old passwords) per window,
# counted per account, not per network address. Behind Docker and Tailscale
# every visitor arrives from the same address (the container gateway), so
# counting by address either locked the whole household out of an account or,
# if the address came from a forwarded header, could be faked to guess
# forever. Every place that checks an account's secret (signing in, Admin
# search unlock, resetting a PIN, changing your own) adds to the same count,
# so having several of them doesn't give more guesses.
#
# So that someone guessing can't lock the owner out, browsers that have
# signed in to the account before ("known devices", OWASP's device-cookie
# defence) are counted separately: each gets its own limit and ignores the
# account-wide one. A stranger's guesses only lock out other strangers.
#
# Lockouts grow (code review, 2026-12-08; Ulises chose it): with a fixed 15
# minute wait, 10 guesses every 15 minutes is about 960 a day, so a 4-digit
# PIN (10,000 possibilities) fell in about 5 days on average. Now each
# lockout that starts within LOCKOUT_MEMORY of an earlier one lasts the next
# step longer, and at most MAX_FAILED_PER_DAY in a day start one too, so a
# determined guesser gets about 30 tries a day once the 1-day pauses start (a 4-digit PIN then
# takes months on average, a 6-digit one decades).
# Typing a PIN wrong now and then never locks anything (10 within 15
# minutes are needed), and the right PIN clears the count.
MAX_FAILED_LOGINS = 10
FAILED_LOGIN_WINDOW = timedelta(minutes=15)
# Slow, paced guessing (9 every 15 minutes never makes 10 in a window) is
# caught by a daily count too (CodeRabbit).
MAX_FAILED_PER_DAY = 30
LOCKOUT_STEPS = (timedelta(minutes=15), timedelta(hours=1), timedelta(days=1))
LOCKOUT_MEMORY = timedelta(days=7)
FAILURE_KEEP = LOCKOUT_MEMORY + timedelta(days=1)

RATING_LEVELS = {
    "G": 1, "TV-Y": 1, "TV-Y7": 1, "TV-Y7-FV": 1, "TV-G": 1,
    "PG": 2, "TV-PG": 2,
    "PG-13": 3, "TV-14": 3,
    "R": 4, "NC-17": 4, "TV-MA": 4, "NR": 4, "UNRATED": 4,
}  # fmt: skip


class AuthError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


@dataclass(frozen=True)
class CurrentUser:
    """The signed-in person, as the endpoints see them (a plain copy, not a database row)."""

    id: int
    username: str
    display_name: str
    is_admin: bool
    is_kid: bool
    max_rating_level: int

    def as_dict(self) -> dict:
        return {
            "id": self.id,
            "username": self.username,
            "display_name": self.display_name,
            "is_admin": self.is_admin,
            "is_kid": self.is_kid,
            "max_rating_level": self.max_rating_level,
            "avatar_color": avatar_color(self.id),
            # uses_pin is added by list/public helpers from the DB row; session
            # snapshots don't always need it, but clients may read it when present.
        }


def _snapshot(user: User) -> CurrentUser:
    return CurrentUser(user.id, user.username, user.display_name, user.is_admin, user.is_kid, user.max_rating_level)


snapshot = _snapshot  # for other modules (e.g. Watch Party's kids' lock check)


def avatar_color(user_id: int) -> str:
    return AVATAR_COLORS[user_id % len(AVATAR_COLORS)]


# ---------------------------------------------------------------------------
# PINs (stored as scrypt hashes in password_hash)
# ---------------------------------------------------------------------------


def hash_password(password: str) -> str:
    """Hash a PIN (or any secret). Name kept for older call sites / tests."""
    salt = secrets.token_bytes(16)
    with _HashSlot():
        digest = hashlib.scrypt(
            password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, maxmem=_SCRYPT_MAXMEM, dklen=32
        )
    encode = base64.b64encode
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${encode(salt).decode()}${encode(digest).decode()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, n, r, p, salt, digest = stored.split("$")
        if scheme != "scrypt":
            return False
        expected = base64.b64decode(digest)
        with _HashSlot():
            actual = hashlib.scrypt(
                password.encode(),
                salt=base64.b64decode(salt),
                n=int(n),
                r=int(r),
                p=int(p),
                maxmem=_SCRYPT_MAXMEM,
                dklen=len(expected),
            )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def check_new_pin(pin: str) -> str:
    """Return the cleaned PIN, or raise if it isn't 4 or 6 digits."""
    cleaned = (pin or "").strip()
    if not PIN_PATTERN.match(cleaned):
        raise AuthError(422, "PINs must be 4 or 6 digits.")
    return cleaned


def normalize_username(username: str) -> str:
    name = username.strip().lower()
    if not USERNAME_PATTERN.match(name):
        raise AuthError(422, "Usernames are 2 to 50 letters, numbers, dots, dashes or underscores.")
    return name


def _clean_display_name(name: str | None, fallback: str) -> str:
    name = " ".join((name or "").split())[:50]
    return name or fallback


def username_from_display(db: Session, display_name: str) -> str:
    """Make a unique internal username from the name shown on the tile."""
    base = re.sub(r"[^a-z0-9._-]+", "", display_name.strip().lower().replace(" ", "."))[:40] or "profile"
    if len(base) < 2:
        base = (base + "xx")[:2]
    candidate = base
    n = 2
    while db.scalar(select(User.id).where(User.username == candidate)) is not None:
        suffix = f".{n}"
        candidate = f"{base[: 50 - len(suffix)]}{suffix}"
        n += 1
    return candidate


# ---------------------------------------------------------------------------
# Accounts
# ---------------------------------------------------------------------------


def admin_without_pin(db: Session) -> bool:
    """Whether an administrator has no PIN (see set_admin_pin_with_setup_code)."""
    return db.scalar(select(User.id).where(User.is_admin.is_(True), User.uses_pin.is_(False)).limit(1)) is not None


def has_users(db: Session) -> bool:
    return db.scalar(select(func.count()).select_from(User)) > 0


SETUP_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I/L mix-ups
SETUP_CODE = "".join(secrets.choice(SETUP_CODE_ALPHABET) for _ in range(8))


def _check_setup_code(db: Session, code: str, address: str) -> None:
    # Counted per address and per code: restarting the backend makes a new
    # code and so a fresh count. The documented way back in after a lockout
    # is a restart, and the address may be shared by the whole household
    # behind Docker, so a stranger mustn't be able to block it for a day
    # (CodeRabbit).
    key = ("setup code", f"{address}:{_token_hash(SETUP_CODE)[:12]}")
    wait = _locked_for(db, key)
    if wait:
        raise AuthError(429, f"Too many wrong setup codes. Try again in {wait}, or restart the backend for a new code.")
    cleaned = re.sub(r"[\s-]", "", code).upper()
    if not hmac.compare_digest(cleaned.encode(), SETUP_CODE.encode()):
        _record_failure(db, key)
        raise AuthError(
            403,
            "Wrong setup code. Find it in the server's log: run "
            '"docker compose logs backend" on the server and look for "setup code".',
        )


def _pin_or_open(pin: str | None) -> tuple[str, bool]:
    """Return (password_hash, uses_pin). Empty/None pin means open profile (tap to enter)."""
    cleaned = (pin or "").strip()
    if not cleaned:
        # Not a scrypt hash, so it can never match anything (verify_password
        # refuses other schemes); sign-in skips the check for open profiles
        # anyway. Not hashed: hashing is slow on purpose and only 2 run at
        # once, so making open profiles hash let a loop of "add profile"
        # requests hold up everyone's sign-in (code review, 2026-12-08).
        return f"open${secrets.token_urlsafe(16)}", False
    return hash_password(check_new_pin(cleaned)), True


# The administrator's profile always has a secret (Ulises, 2026-12-07): an
# open admin tile would make anyone on the network an administrator. So the
# first account needs a PIN, the admin's PIN can't be removed, and only a
# profile with a PIN (or its password from before PINs) can be made admin.
ADMIN_NEEDS_PIN = "The administrator's profile needs a PIN."


def _set_pin(user: User, pin: str | None) -> None:
    """Give an account a new PIN, or make it open (None/empty). Either way any
    old password is gone, so its tile asks for a PIN (or nothing) from now on."""
    if user.is_admin and not (pin or "").strip():
        raise AuthError(409, ADMIN_NEEDS_PIN + " Set a new one instead of removing it.")
    user.password_hash, user.uses_pin = _pin_or_open(pin)
    user.password_login = False


def _forget_sign_ins(db: Session, user_id: int) -> None:
    """A changed PIN signs that person out everywhere, and no browser counts
    as a known device of theirs any more (see _failure_key)."""
    db.execute(delete(UserSession).where(UserSession.user_id == user_id))
    db.execute(delete(KnownDevice).where(KnownDevice.user_id == user_id))


def set_admin_pin_with_setup_code(
    db: Session, admin_profile_id: int, setup_code: str, pin: str | None, address: str
) -> CurrentUser:
    """Give an administrator who has no PIN one, proven by the setup code from
    the backend's log (only whoever runs the server can read it). Only for an
    admin left without a secret by an early test version of PINs: such a
    profile can't be opened with a tap, so this is the way back in."""
    _check_setup_code(db, setup_code, address)
    admin = _locked_user(db, admin_profile_id)
    if admin is None or not admin.is_admin:
        raise AuthError(404, "No such administrator.")
    if admin.uses_pin:
        db.rollback()
        raise AuthError(409, "This administrator already has a PIN. Use it, or Forgot PIN.")
    if not (pin or "").strip():
        raise AuthError(422, ADMIN_NEEDS_PIN)
    _set_pin(admin, pin)
    _forget_sign_ins(db, admin.id)
    db.commit()
    return _snapshot(admin)


def create_first_admin(
    db: Session,
    pin: str | None,
    display_name: str | None,
    setup_code: str,
    address: str,
    username: str | None = None,
) -> CurrentUser:
    """Create the very first account (an administrator). It needs a PIN
    (see ADMIN_NEEDS_PIN)."""
    if has_users(db):
        raise AuthError(409, "The first account has already been created. Sign in instead.")
    _check_setup_code(db, setup_code, address)
    if not (pin or "").strip():
        raise AuthError(422, ADMIN_NEEDS_PIN)
    password_hash, uses_pin = _pin_or_open(pin)
    db.execute(text("SELECT pg_advisory_xact_lock(726354)"))
    if has_users(db):
        raise AuthError(409, "The first account has already been created. Sign in instead.")
    shown = _clean_display_name(display_name, "Admin")
    name = normalize_username(username) if username else username_from_display(db, shown)
    user = User(
        username=name,
        display_name=shown,
        password_hash=password_hash,
        uses_pin=uses_pin,
        password_login=False,
        is_admin=True,
        is_kid=False,
        max_rating_level=4,
        created_at=datetime.now(UTC),
    )
    db.add(user)
    db.flush()
    db.execute(update(WatchProgress).where(WatchProgress.user_id.is_(None)).values(user_id=user.id))
    # ...and its finished titles get their watch history now, as the start-up
    # fill-in (db._add_missing_columns) would, so they show as watched at once.
    db.execute(
        text(
            "INSERT INTO watch_history (user_id, media_id, finished_at) "
            "SELECT user_id, media_id, updated_at FROM watch_progress WHERE completed AND user_id = :user_id"
        ),
        {"user_id": user.id},
    )
    db.commit()
    return _snapshot(user)


# Anyone may add a profile from Who's watching (Ulises, 2026-12-07), so there
# is a ceiling on how many exist, and on how fast they can be added there
# (code review, 2026-12-08): a loop could otherwise fill the screen with tiles.
MAX_PROFILES = 50
_NEW_PROFILE_LOCK = 0x686D70726F66  # "hmprof"
_FAILURE_LOCK_SPACE = 0x686D6669  # "hmfi": one guess per wrong-try count at a time
PUBLIC_PROFILES_PER_WINDOW = 10
PUBLIC_PROFILE_WINDOW_SECONDS = 10 * 60
_public_profile_times: list[float] = []
_public_profile_lock = threading.Lock()


def allow_public_profile() -> None:
    """Count one profile added from Who's watching; 429 past the limit."""
    with _public_profile_lock:
        cutoff = time.monotonic() - PUBLIC_PROFILE_WINDOW_SECONDS
        _public_profile_times[:] = [t for t in _public_profile_times if t > cutoff]
        if len(_public_profile_times) >= PUBLIC_PROFILES_PER_WINDOW:
            raise AuthError(429, "Too many new profiles just now. Wait a few minutes and try again.")
        _public_profile_times.append(time.monotonic())


def create_user(
    db: Session,
    pin: str | None,
    display_name: str | None,
    is_admin: bool,
    is_kid: bool,
    max_rating_level: int,
    username: str | None = None,
) -> CurrentUser:
    # One profile is added at a time (held until commit), so two requests
    # can't both take the last free place (CodeRabbit).
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _NEW_PROFILE_LOCK})
    if db.scalar(select(func.count()).select_from(User)) >= MAX_PROFILES:
        raise AuthError(409, f"There can be at most {MAX_PROFILES} profiles. Remove one in People first.")
    # Kids' profiles are always open (tap to enter) — no PIN.
    password_hash, uses_pin = _pin_or_open(None if is_kid else pin)
    shown = _clean_display_name(display_name, "Profile")
    name = normalize_username(username) if username else username_from_display(db, shown)
    if db.scalar(select(User.id).where(User.username == name)) is not None:
        raise AuthError(409, "That username is taken.")
    # Only one administrator is allowed. New people are never created as admin
    # while one already exists — use transfer_admin instead.
    already_has_admin = db.scalar(select(func.count()).select_from(User).where(User.is_admin.is_(True))) > 0
    if is_admin and not is_kid and already_has_admin:
        raise AuthError(
            409,
            "There can only be one administrator. Open People and use “Make administrator” to transfer it.",
        )
    user = User(
        username=name,
        display_name=shown,
        password_hash=password_hash,
        uses_pin=uses_pin,
        password_login=False,
        is_admin=(is_admin and not is_kid and not already_has_admin),
        is_kid=is_kid,
        max_rating_level=max_rating_level if is_kid else 4,
        created_at=datetime.now(UTC),
    )
    db.add(user)
    db.commit()
    return _snapshot(user)


def public_profiles(db: Session) -> list[dict]:
    """Safe fields for the Who's watching screen (no secrets)."""
    return [
        {
            "id": u.id,
            "display_name": u.display_name,
            "is_kid": u.is_kid,
            "is_admin": u.is_admin,
            "avatar_color": avatar_color(u.id),
            # New kids' profiles are open; a kid account from before PINs
            # keeps its old password until an adult clears it.
            "uses_pin": bool(u.uses_pin),
            "password_login": bool(u.uses_pin and u.password_login),
        }
        for u in db.scalars(select(User).order_by(User.id))
    ]


def list_users(db: Session) -> list[dict]:
    return [secret_fields(u) for u in db.scalars(select(User).order_by(User.id))]


def secret_fields(user: User) -> dict:
    """A person's details plus whether their tile asks for a PIN or an old password."""
    return {
        **_snapshot(user).as_dict(),
        "uses_pin": bool(user.uses_pin),
        "password_login": bool(user.uses_pin and user.password_login),
    }


def list_admins(db: Session) -> list[dict]:
    """Admin tiles for the kids' Admin search unlock (id + display name + colour)."""
    return [
        {
            "id": u.id,
            "display_name": u.display_name,
            "avatar_color": avatar_color(u.id),
            "uses_pin": bool(u.uses_pin),
            "password_login": bool(u.uses_pin and u.password_login),
        }
        for u in db.scalars(select(User).where(User.is_admin.is_(True)).order_by(User.id))
    ]


def _locked_user(db: Session, user_id: int) -> User | None:
    """The account's row, locked until commit and freshly read (not a cached
    copy), so PIN changes and resets for one account take turns.

    FOR NO KEY UPDATE (key_share): it still makes changes take turns, but
    doesn't block the key check of a sign-in being saved for this account
    at the same moment, which could otherwise deadlock (CodeRabbit)."""
    return db.scalar(
        select(User).where(User.id == user_id).with_for_update(key_share=True).execution_options(populate_existing=True)
    )


# Every change to who is administrator (and every check that an administrator
# approved something) takes this one lock, so they happen one at a time and
# each sees the roles as the one before left them (CodeRabbit: a transfer
# admitted before another one committed could undo it; a profile made a kid
# during a transfer could end up a kid administrator).
_ADMIN_ROLES_LOCK = 0x686D61646D696E  # "hmadmin"


def _lock_admin_roles(db: Session) -> None:
    db.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": _ADMIN_ROLES_LOCK})


def _current_admin(db: Session, actor: CurrentUser) -> User:
    """The actor's row, read again under the roles lock: refused if they are no
    longer the administrator (their request may have waited for a transfer)."""
    _lock_admin_roles(db)
    row = _locked_user(db, actor.id)
    if row is None or not row.is_admin:
        db.rollback()
        raise AuthError(403, "Only the administrator can do that.")
    return row


def update_user(db: Session, actor: CurrentUser, user_id: int, changes: dict) -> CurrentUser:
    pin = changes.get("pin")
    changes_secret = bool(pin or changes.get("clear_pin") or changes.get("is_kid"))
    if user_id != actor.id:
        # Editing someone else is an administrator's job: take the roles lock
        # and check the actor is still admin, so an edit that waited behind a
        # handoff can't apply with rights the actor has just lost (CodeRabbit).
        # Making someone a kid also takes turns with transfers this way.
        _current_admin(db, actor)
    elif changes.get("is_kid"):
        _lock_admin_roles(db)
    # A PIN change locks the row: it then waits for (and cleans up after)
    # someone changing their own PIN at the same moment (CodeRabbit).
    user = _locked_user(db, user_id) if changes_secret else db.get(User, user_id)
    if user is None:
        raise AuthError(404, "No such account.")
    if "display_name" in changes and changes["display_name"] is not None:
        user.display_name = _clean_display_name(changes["display_name"], user.username)
    if changes.get("clear_pin"):
        _set_pin(user, None)
        _forget_sign_ins(db, user.id)
    if pin:
        if user.is_kid or changes.get("is_kid"):
            raise AuthError(409, "Kids' profiles don't use a PIN.")
        _set_pin(user, pin)
        _forget_sign_ins(db, user.id)
    becomes_kid = bool(changes.get("is_kid")) and not user.is_kid
    if "is_kid" in changes and changes["is_kid"] is not None:
        user.is_kid = changes["is_kid"]
    if "max_rating_level" in changes and changes["max_rating_level"] is not None:
        user.max_rating_level = changes["max_rating_level"]
    if "is_admin" in changes and changes["is_admin"] is not None:
        # Admin changes go through transfer_admin / revoke_admin so there is
        # never more than one administrator.
        raise AuthError(
            409,
            "Administrator rights are transferred in People (Make administrator / Revoke administrator).",
        )
    if user.is_kid and user.is_admin:
        db.rollback()
        raise AuthError(409, "Transfer administrator rights to someone else before making this a kids' profile.")
    if user.is_kid:
        # Turned into a kid: kids' profiles are open, so drop the adult PIN.
        # (Only then: a kid account from before PINs keeps its old password
        # until an adult clears it, so editing its name doesn't open it.)
        if becomes_kid and user.uses_pin:
            _set_pin(user, None)
            _forget_sign_ins(db, user.id)
    else:
        user.max_rating_level = 4
    # No admin clean-up here: an ordinary edit must never choose who loses
    # administrator rights (CodeRabbit). See _ensure_an_admin.
    db.commit()
    return _snapshot(user)


def transfer_admin(db: Session, actor: CurrentUser, new_admin_id: int) -> CurrentUser:
    """Make someone the only administrator. The previous admin loses admin rights."""
    if not actor.is_admin:
        raise AuthError(403, "Only the administrator can approve admin access.")
    # Roles and the target are read again under the lock, so a transfer that
    # waited for another one sees that its actor is no longer admin, and a
    # target made a kid meanwhile is seen as a kid.
    _current_admin(db, actor)
    target = _locked_user(db, new_admin_id)
    if target is None:
        db.rollback()
        raise AuthError(404, "No such account.")
    if target.is_kid:
        db.rollback()
        raise AuthError(409, "A kids' profile can't be the administrator.")
    if not target.uses_pin:
        db.rollback()
        raise AuthError(409, f"Give {target.display_name} a PIN first: " + ADMIN_NEEDS_PIN.lower())
    if target.id == actor.id:
        db.rollback()
        return _snapshot(target)
    # Every other administrator steps down (also any left over from versions
    # that allowed several): this is the one place that decides that.
    for admin in db.scalars(select(User).where(User.is_admin.is_(True)).with_for_update(key_share=True)):
        admin.is_admin = False
    target.is_admin = True
    target.max_rating_level = 4
    db.commit()
    return _snapshot(target)


def revoke_admin(db: Session, actor: CurrentUser, user_id: int) -> CurrentUser:
    """Remove administrator rights from someone else. You stay the sole admin."""
    if not actor.is_admin:
        raise AuthError(403, "Only the administrator can revoke admin access.")
    if user_id == actor.id:
        raise AuthError(409, "You can't revoke your own administrator rights. Transfer them to someone else first.")
    _current_admin(db, actor)
    target = _locked_user(db, user_id)
    if target is None:
        db.rollback()
        raise AuthError(404, "No such account.")
    target.is_admin = False
    _ensure_an_admin(db)
    db.commit()
    return _snapshot(target)


def delete_user(db: Session, actor: CurrentUser, user_id: int) -> None:
    if user_id == actor.id:
        raise AuthError(409, "You can't delete your own account.")
    # Under the roles lock like every other admin action, so a removal that
    # waited behind a handoff can't apply with rights the actor just lost.
    _current_admin(db, actor)
    user = _locked_user(db, user_id)
    if user is None:
        raise AuthError(404, "No such account.")
    if user.is_admin:
        db.rollback()
        raise AuthError(409, "Transfer administrator rights to someone else before removing this profile.")
    db.delete(user)
    db.flush()
    _ensure_an_admin(db)
    db.commit()


def _ensure_an_admin(db: Session) -> None:
    """There is always an administrator. Extra administrators left over from
    versions that allowed several are left alone here: only the admin decides,
    by revoking them or transferring (transfer_admin makes one the only admin)."""
    db.flush()
    if db.scalar(select(func.count()).select_from(User).where(User.is_admin.is_(True))) == 0:
        db.rollback()
        raise AuthError(409, "There must always be one administrator.")


# ---------------------------------------------------------------------------
# Signing in and out
# ---------------------------------------------------------------------------


# token_hash -> (kid_user_id, admin_user_id, fingerprint of the admin's PIN, expires_at UTC)
_admin_unlocks: dict[str, tuple[int, int, str, datetime]] = {}
_admin_unlocks_lock = threading.Lock()


def _key_text(key: tuple[str, str]) -> str:
    return f"{key[0]}:{key[1]}"[:120]


def _lock_end(times: list[datetime]) -> datetime | None:
    """When the latest lockout ends, worked out from the wrong tries (oldest
    first): MAX_FAILED_LOGINS of them within FAILED_LOGIN_WINDOW, or
    MAX_FAILED_PER_DAY within a day, start a lockout, and each one that
    starts within LOCKOUT_MEMORY of earlier ones lasts one step longer
    (LOCKOUT_STEPS). None if there was no lockout."""
    window: list[datetime] = []
    day: list[datetime] = []
    starts: list[datetime] = []
    end = None
    for t in times:
        window = [w for w in window if w > t - FAILED_LOGIN_WINDOW]
        window.append(t)
        day = [d for d in day if d > t - timedelta(days=1)]
        day.append(t)
        if len(window) >= MAX_FAILED_LOGINS or len(day) >= MAX_FAILED_PER_DAY:
            earlier = sum(1 for start in starts if start > t - LOCKOUT_MEMORY)
            starts.append(t)
            end = t + LOCKOUT_STEPS[min(earlier, len(LOCKOUT_STEPS) - 1)]
            window, day = [], []
    return end


def _wait_text(left: timedelta) -> str:
    minutes = max(1, -(-int(left.total_seconds()) // 60))  # rounded up
    if minutes < 90:
        return f"{minutes} minute{'s' if minutes != 1 else ''}"
    hours = -(-minutes // 60)
    return f"{hours} hours"


def _locked_for(db: Session, key: tuple[str, str]) -> str | None:
    """How long this count is still locked, in words, or None if it isn't.

    Read with the request's own session: opening a second connection here
    let ~15 simultaneous sign-ins each hold one connection while waiting for
    another, which emptied the pool for everyone (CodeRabbit).

    Only one guess per count is checked at a time (a lock held until the
    guess is counted or the request ends), so a burst of simultaneous
    guesses can't all read the same count before any is saved. A guess that
    finds another one being checked is turned away at once rather than
    waiting, since waiting would hold a connection."""
    got_turn = db.scalar(
        text("SELECT pg_try_advisory_xact_lock(:space, hashtext(:key))"),
        {"space": _FAILURE_LOCK_SPACE, "key": _key_text(key)},
    )
    if not got_turn:
        return "a moment"
    now = datetime.now(UTC)
    times = list(
        db.scalars(
            select(SignInFailure.failed_at)
            .where(SignInFailure.key == _key_text(key), SignInFailure.failed_at > now - FAILURE_KEEP)
            .order_by(SignInFailure.failed_at)
        )
    )
    end = _lock_end(times)
    return _wait_text(end - now) if end is not None and end > now else None


def _record_failure(db: Session, key: tuple[str, str]) -> None:
    """Count a wrong guess, saved at once with the request's own session.

    Every caller raises right after, and none has a change waiting to be
    saved at that point (approvals are checked before taking any lock), so
    nothing else is saved with it. Saving also ends the turn taken in
    _locked_for, only once the guess is counted."""
    now = datetime.now(UTC)
    db.add(SignInFailure(key=_key_text(key), failed_at=now))
    db.execute(delete(SignInFailure).where(SignInFailure.failed_at < now - FAILURE_KEEP))
    db.commit()


def _clear_failures(db: Session, key: tuple[str, str]) -> None:
    """The right secret clears the count; saved with the caller's change."""
    db.execute(delete(SignInFailure).where(SignInFailure.key == _key_text(key)))


def forget_failures() -> None:
    """Forget every wrong try (for tests)."""
    with SessionLocal() as session:
        session.execute(delete(SignInFailure))
        session.commit()


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _known_device(db: Session, user: User | None, device_tokens: list[str]) -> KnownDevice | None:
    """The browser's known-device entry for this account, if it has a valid one."""
    if user is None or not device_tokens:
        return None
    hashes = [_token_hash(t) for t in device_tokens if 0 < len(t) <= 100]
    if not hashes:
        return None
    return db.scalar(
        select(KnownDevice).where(
            KnownDevice.user_id == user.id,
            KnownDevice.token_hash.in_(hashes),
            KnownDevice.expires_at > datetime.now(UTC),
        )
    )


def _failure_key(account_id: int, device: KnownDevice | None, exists: bool = True) -> tuple[str, str]:
    """Whose count a wrong guess goes on: this browser's own if it's a known
    device of the account, otherwise the account's one shared count. Guesses
    at profiles that don't exist share one count, so made-up ids can't add
    rows without end."""
    if device:
        return ("device", str(device.id))
    return ("account", str(account_id) if exists else "unknown")


def _check_secret(
    db: Session, user: User | None, account_id: int, secret: str | None, device_tokens: list[str] | None
) -> KnownDevice | None:
    """Check an account's PIN (or old password), counting wrong guesses.

    Open accounts (no PIN) pass without a check. Raises 429 when the count is
    full and 401 when the secret is wrong (or the account doesn't exist; a
    real hash is still checked then, so both take as long). Returns the
    browser's known-device entry for the account, if any."""
    device = _known_device(db, user, device_tokens or [])
    key = _failure_key(account_id, device, exists=user is not None)
    wait = _locked_for(db, key)
    if wait:
        raise AuthError(
            429,
            f"Too many wrong tries for this profile. Try again in {wait}, or use a device "
            "that has signed in to it before.",
        )
    if user is not None and not user.uses_pin:
        return device
    cleaned = (secret or "").strip()[:PASSWORD_MAX_LENGTH]
    valid = verify_password(cleaned or "x", user.password_hash if user else _DUMMY_HASH)
    if user is None or not valid or not cleaned:
        _record_failure(db, key)
        raise AuthError(401, "Wrong password." if user is not None and user.password_login else "Wrong PIN.")
    _clear_failures(db, key)
    return device


def login(
    db: Session,
    profile_id: int,
    *,
    pin: str | None = None,
    password: str | None = None,
    device_tokens: list[str] | None = None,
) -> tuple[str, CurrentUser, str | None]:
    """Unlock a profile: its PIN (or old password) if it has one; open
    profiles unlock on a tap. Returns a new session token (for the cookie),
    the person, and a new known-device token for this browser (None if it
    already had one; it's renewed instead)."""
    user = db.get(User, profile_id)
    if user is not None and user.is_admin and not user.uses_pin:
        raise AuthError(409, ADMIN_NEEDS_PIN + " Set one with the setup code from the server's log.")
    device = _check_secret(db, user, profile_id, pin or password, device_tokens)
    assert user is not None  # _check_secret refuses missing profiles
    # Save the cleared count now, so this transaction holds no failure row
    # while it waits for the account row below: a PIN change takes them in
    # the other order (account, then failures), and the two would deadlock.
    db.commit()
    # The PIN may have been changed while it was being checked. Read it
    # again under a shared lock (which waits for a change being saved): if it
    # differs, this sign-in used the old one and must not leave a session or
    # known device behind (CodeRabbit).
    current = db.execute(
        select(User.password_hash, User.uses_pin)
        .where(User.id == user.id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    ).first()
    if current is None or tuple(current) != (user.password_hash, user.uses_pin):
        db.rollback()
        raise AuthError(401, "Wrong PIN.")
    token, new_device_token = _start_session(db, user.id, device)
    db.commit()
    return token, _snapshot(user), new_device_token


def start_session(db: Session, user_id: int) -> tuple[str, str | None]:
    """Sign in a person who just proved who they are some other way (the
    first-start setup code): no wrong-PIN count applies."""
    token, device_token = _start_session(db, user_id, None)
    db.commit()
    return token, device_token


def _start_session(db: Session, user_id: int, device: KnownDevice | None) -> tuple[str, str | None]:
    """Add a sign-in (and a known-device entry, unless renewing `device`); the caller commits."""
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    db.add(
        UserSession(token_hash=_token_hash(token), user_id=user_id, created_at=now, expires_at=now + SESSION_LIFETIME)
    )
    new_device_token = None
    if device:
        device.expires_at = now + DEVICE_LIFETIME
    else:
        new_device_token = secrets.token_urlsafe(32)
        db.add(
            KnownDevice(
                token_hash=_token_hash(new_device_token),
                user_id=user_id,
                created_at=now,
                expires_at=now + DEVICE_LIFETIME,
            )
        )
    # Tidy up: sign-ins and known devices that have expired.
    db.execute(delete(UserSession).where(UserSession.expires_at < now))
    db.execute(delete(KnownDevice).where(KnownDevice.expires_at < now))
    return token, new_device_token


def valid_device_tokens(db: Session, tokens: list[str]) -> list[str]:
    """The tokens (in their order) that are still a known device of some account."""
    hashes = {_token_hash(t): t for t in tokens if 0 < len(t) <= 100}
    if not hashes:
        return []
    live = set(
        db.scalars(
            select(KnownDevice.token_hash).where(
                KnownDevice.token_hash.in_(list(hashes)), KnownDevice.expires_at > datetime.now(UTC)
            )
        )
    )
    return [t for h, t in hashes.items() if h in live]


def change_own_pin(
    db: Session,
    user: CurrentUser,
    current_secret: str | None,
    new_pin: str | None,
    display_name: str | None = None,
    device_tokens: list[str] | None = None,
) -> tuple[CurrentUser, str, str]:
    """Set, change or clear (new_pin None) your own PIN. Needs your current PIN
    or old password if you have one, so a browser someone left signed in
    can't be used to take the profile over. Kids can't (an adult manages
    their profile). Every other browser is signed out; this one gets a fresh
    sign-in and known-device token: (person, session token, device token).
    Saved in one go, under a lock on the account's row."""
    if user.is_kid:
        raise AuthError(403, "Ask an adult to change your PIN.")
    if new_pin:
        check_new_pin(new_pin)
    row = _locked_user(db, user.id)
    if row is None:
        raise AuthError(404, "No such account.")
    if row.is_kid:  # made a kid since this request started
        db.rollback()
        raise AuthError(403, "Ask an adult to change your PIN.")
    try:
        # Checked against the PIN as it is now, after any change that got here first.
        _check_secret(db, row, row.id, current_secret, device_tokens)
    except AuthError as error:
        db.rollback()  # release the lock
        if error.status_code == 401:
            raise AuthError(403, "Your current PIN isn't right.") from error
        raise
    _set_pin(row, new_pin)
    if display_name is not None:
        row.display_name = _clean_display_name(display_name, row.username)
    _forget_sign_ins(db, row.id)
    token, device_token = _start_session(db, row.id, None)
    db.commit()
    assert device_token is not None  # always new: the change forgot every device
    return _snapshot(row), token, device_token


def user_for_token(db: Session, token: str | None) -> CurrentUser | None:
    if not token or len(token) > 100:
        return None
    row = db.execute(
        select(User, UserSession.expires_at)
        .join(UserSession, UserSession.user_id == User.id)
        .where(UserSession.token_hash == _token_hash(token))
    ).first()
    if row is None or row[1] < datetime.now(UTC):
        return None
    return _snapshot(row[0])


def logout(db: Session, token: str | None) -> None:
    if token:
        db.execute(delete(UserSession).where(UserSession.token_hash == _token_hash(token)))
        db.commit()


# ---------------------------------------------------------------------------
# Admin search unlock (kids' profiles only)
# ---------------------------------------------------------------------------


def _admin_or_none(db: Session, admin_profile_id: int) -> User | None:
    """The administrator's row, freshly read (not a cached copy)."""
    admin = db.scalar(select(User).where(User.id == admin_profile_id).execution_options(populate_existing=True))
    return admin if admin is not None and admin.is_admin else None


def _pin_fingerprint(user: User) -> str:
    """Changes whenever the account's PIN does (the hash is re-salted each time)."""
    return _token_hash(user.password_hash)


def _confirm_admin(db: Session, admin_profile_id: int, secret: str | None, device_tokens: list[str] | None) -> User:
    """The administrator, after checking their PIN (on their one shared count).
    An administrator left without a PIN approves nothing (see ADMIN_NEEDS_PIN)."""
    admin = _admin_or_none(db, admin_profile_id)
    if admin is not None and not admin.uses_pin:
        raise AuthError(409, ADMIN_NEEDS_PIN + " Set one with the setup code from the server's log.")
    try:
        _check_secret(db, admin, admin_profile_id, secret, device_tokens)
    except AuthError as error:
        if error.status_code == 401:
            raise AuthError(401, "Wrong administrator PIN.") from error
        raise
    assert admin is not None
    return admin


def create_admin_unlock(
    db: Session, kid: CurrentUser, admin_profile_id: int, pin: str | None, device_tokens: list[str] | None = None
) -> str:
    """Unlock Admin search on a kids' profile, after the administrator's PIN."""
    if not kid.is_kid:
        raise AuthError(409, "Admin search unlock is only for kids' profiles.")
    admin = _confirm_admin(db, admin_profile_id, pin, device_tokens)
    # Taken from the row whose PIN was just checked, before the rollback
    # (which would make the next read fetch it again, maybe with a new PIN).
    admin_id, fingerprint = admin.id, _pin_fingerprint(admin)
    db.commit()  # saves the cleared wrong-PIN count; nothing else is pending
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + ADMIN_UNLOCK_LIFETIME
    with _admin_unlocks_lock:
        _admin_unlocks[_token_hash(token)] = (kid.id, admin_id, fingerprint, expires)
        # Drop expired entries so the dict can't grow without bound.
        now = datetime.now(UTC)
        for stale in [h for h, (*_, exp) in _admin_unlocks.items() if exp < now]:
            del _admin_unlocks[stale]
    return token


def admin_unlock_active(db: Session, token: str | None, kid: CurrentUser) -> bool:
    """Whether this kid's Admin search unlock still holds. It ends early when
    the administrator who gave it stops being admin or changes their PIN
    (CodeRabbit: it used to run on for up to 30 minutes after a handoff)."""
    if not kid.is_kid or not token or len(token) > 100:
        return False
    digest = _token_hash(token)
    with _admin_unlocks_lock:
        row = _admin_unlocks.get(digest)
    if row is None:
        return False
    kid_id, admin_id, fingerprint, expires = row
    valid = kid_id == kid.id and expires >= datetime.now(UTC)
    if valid:
        admin = _admin_or_none(db, admin_id)
        valid = admin is not None and admin.uses_pin and _pin_fingerprint(admin) == fingerprint
    if not valid:
        with _admin_unlocks_lock:
            _admin_unlocks.pop(digest, None)
    return valid


def clear_admin_unlock(token: str | None) -> None:
    if not token:
        return
    with _admin_unlocks_lock:
        _admin_unlocks.pop(_token_hash(token), None)


def reset_pin_with_admin(
    db: Session,
    profile_id: int,
    admin_profile_id: int,
    admin_pin: str | None,
    new_pin: str | None,
    *,
    clear_pin: bool = False,
    device_tokens: list[str] | None = None,
) -> CurrentUser:
    """Set or clear (clear_pin=True, never by leaving the PIN out) a profile's
    PIN after the administrator confirms with their PIN."""
    if not clear_pin:
        if not (new_pin or "").strip():
            raise AuthError(422, "Enter the new PIN, or choose Remove PIN.")
        check_new_pin(new_pin or "")
    # The administrator's PIN is checked first, without any lock: this path
    # is public, and waiting for the roles lock while holding a database
    # connection let a flood of wrong guesses fill the pool (CodeRabbit).
    # Then, under the roles lock, the approval is checked again (still the
    # administrator, same PIN), so a reset approved by an admin who is
    # handing over or changing their PIN can't land afterwards.
    admin = _confirm_admin(db, admin_profile_id, admin_pin, device_tokens)
    fingerprint = _pin_fingerprint(admin)
    # Save the cleared count before taking any lock: a PIN change holds the
    # account row and then clears failures, so holding a failure row while
    # waiting for an account row could deadlock with it (CodeRabbit).
    db.commit()
    _lock_admin_roles(db)
    # The administrator's row stays locked until the reset is saved, so their
    # own PIN change (which locks that row but not the roles) can't slip in
    # between this check and the reset (CodeRabbit).
    admin = _locked_user(db, admin_profile_id)
    if admin is None or not admin.is_admin or not admin.uses_pin or _pin_fingerprint(admin) != fingerprint:
        db.rollback()
        raise AuthError(403, "That administrator's approval no longer holds. Try again.")
    target = _locked_user(db, profile_id)
    if target is None:
        db.rollback()
        raise AuthError(404, "No such profile.")
    if target.is_kid and not clear_pin and (new_pin or "").strip():
        raise AuthError(409, "Kids' profiles don't use a PIN.")
    _set_pin(target, None if clear_pin else new_pin)
    _forget_sign_ins(db, target.id)
    db.commit()
    return _snapshot(target)


# ---------------------------------------------------------------------------
# Kids' lock
# ---------------------------------------------------------------------------


def allowed_certifications(user: CurrentUser) -> list[str] | None:
    """The ratings this person may see, or None for "everything"."""
    if not user.is_kid:
        return None
    return [rating for rating, level in RATING_LEVELS.items() if level <= user.max_rating_level]


def may_view(user: CurrentUser, certification: str | None) -> bool:
    allowed = allowed_certifications(user)
    return allowed is None or (certification or "").upper() in allowed
