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
  guesses are slowed: after 10 failures in 15 minutes, that profile (from
  that address) has to wait.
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

from app.models import User, UserSession, WatchProgress

SESSION_COOKIE = "hm_session"
SESSION_LIFETIME = timedelta(days=30)
ADMIN_UNLOCK_COOKIE = "hm_admin_unlock"
ADMIN_UNLOCK_LIFETIME = timedelta(minutes=30)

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


MAX_FAILED_LOGINS = 10
FAILED_LOGIN_WINDOW_SECONDS = 15 * 60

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


def has_users(db: Session) -> bool:
    return db.scalar(select(func.count()).select_from(User)) > 0


SETUP_CODE_ALPHABET = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"  # no 0/O or 1/I/L mix-ups
SETUP_CODE = "".join(secrets.choice(SETUP_CODE_ALPHABET) for _ in range(8))


def _check_setup_code(code: str, address: str) -> None:
    key = ("setup code", address)
    with _failures_lock:
        if len(_recent_failures(key)) >= MAX_FAILED_LOGINS:
            raise AuthError(429, "Too many wrong setup codes. Wait 15 minutes and try again.")
        cleaned = re.sub(r"[\s-]", "", code).upper()
        if not hmac.compare_digest(cleaned.encode(), SETUP_CODE.encode()):
            _failures[key] = [*_recent_failures(key), time.monotonic()]
            raise AuthError(
                403,
                "Wrong setup code. Find it in the server's log: run "
                '"docker compose logs backend" on the server and look for "setup code".',
            )


def _pin_or_open(pin: str | None) -> tuple[str, bool]:
    """Return (password_hash, uses_pin). Empty/None pin means open profile (tap to enter)."""
    cleaned = (pin or "").strip()
    if not cleaned:
        # Unusable random hash; login skips checking when uses_pin is False.
        return hash_password(secrets.token_urlsafe(32)), False
    return hash_password(check_new_pin(cleaned)), True


def create_first_admin(
    db: Session,
    pin: str | None,
    display_name: str | None,
    setup_code: str,
    address: str,
    username: str | None = None,
) -> CurrentUser:
    """Create the very first account (an administrator). PIN is optional."""
    if has_users(db):
        raise AuthError(409, "The first account has already been created. Sign in instead.")
    _check_setup_code(setup_code, address)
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


def create_user(
    db: Session,
    pin: str | None,
    display_name: str | None,
    is_admin: bool,
    is_kid: bool,
    max_rating_level: int,
    username: str | None = None,
) -> CurrentUser:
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
            # Kids never ask for a PIN on Who's watching.
            "uses_pin": bool(u.uses_pin) and not u.is_kid,
        }
        for u in db.scalars(select(User).order_by(User.id))
    ]


def list_users(db: Session) -> list[dict]:
    return [{**_snapshot(u).as_dict(), "uses_pin": bool(u.uses_pin)} for u in db.scalars(select(User).order_by(User.id))]


def list_admins(db: Session) -> list[dict]:
    """Admin tiles for the kids' Admin search unlock (id + display name + colour)."""
    return [
        {
            "id": u.id,
            "display_name": u.display_name,
            "avatar_color": avatar_color(u.id),
            "uses_pin": bool(u.uses_pin),
        }
        for u in db.scalars(select(User).where(User.is_admin.is_(True)).order_by(User.id))
    ]


def update_user(db: Session, actor: CurrentUser, user_id: int, changes: dict) -> CurrentUser:
    user = db.get(User, user_id)
    if user is None:
        raise AuthError(404, "No such account.")
    if "display_name" in changes and changes["display_name"] is not None:
        user.display_name = _clean_display_name(changes["display_name"], user.username)
    if changes.get("clear_pin"):
        user.password_hash, user.uses_pin = _pin_or_open(None)
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    pin = changes.get("pin") or changes.get("password")
    if pin:
        if user.is_kid or changes.get("is_kid"):
            raise AuthError(409, "Kids' profiles don't use a PIN.")
        cleaned = check_new_pin(pin)
        user.password_hash = hash_password(cleaned)
        user.uses_pin = True
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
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
    if user.is_kid:
        user.is_admin = False
        # Kids stay open — drop any PIN that was set earlier as an adult.
        if user.uses_pin:
            user.password_hash, user.uses_pin = _pin_or_open(None)
            db.execute(delete(UserSession).where(UserSession.user_id == user.id))
    else:
        user.max_rating_level = 4
    _ensure_single_admin(db, prefer_id=actor.id)
    db.commit()
    return _snapshot(user)


def transfer_admin(db: Session, actor: CurrentUser, new_admin_id: int) -> CurrentUser:
    """Make someone the only administrator. The previous admin loses admin rights."""
    if not actor.is_admin:
        raise AuthError(403, "Only the administrator can approve admin access.")
    target = db.get(User, new_admin_id)
    if target is None:
        raise AuthError(404, "No such account.")
    if target.is_kid:
        raise AuthError(409, "A kids' profile can't be the administrator.")
    if target.id == actor.id:
        return _snapshot(target)
    for admin in db.scalars(select(User).where(User.is_admin.is_(True))):
        admin.is_admin = False
    target.is_admin = True
    target.is_kid = False
    target.max_rating_level = 4
    _ensure_single_admin(db, prefer_id=target.id)
    db.commit()
    return _snapshot(target)


def revoke_admin(db: Session, actor: CurrentUser, user_id: int) -> CurrentUser:
    """Remove administrator rights from someone else. You stay the sole admin."""
    if not actor.is_admin:
        raise AuthError(403, "Only the administrator can revoke admin access.")
    if user_id == actor.id:
        raise AuthError(409, "You can't revoke your own administrator rights. Transfer them to someone else first.")
    target = db.get(User, user_id)
    if target is None:
        raise AuthError(404, "No such account.")
    target.is_admin = False
    _ensure_single_admin(db, prefer_id=actor.id)
    db.commit()
    return _snapshot(target)


def delete_user(db: Session, actor: CurrentUser, user_id: int) -> None:
    if user_id == actor.id:
        raise AuthError(409, "You can't delete your own account.")
    user = db.get(User, user_id)
    if user is None:
        raise AuthError(404, "No such account.")
    if user.is_admin:
        raise AuthError(409, "Transfer administrator rights to someone else before removing this profile.")
    db.delete(user)
    db.flush()
    _ensure_single_admin(db, prefer_id=actor.id)
    db.commit()


def _ensure_single_admin(db: Session, prefer_id: int | None = None) -> None:
    """At least one administrator, and never more than one."""
    db.flush()
    admins = list(db.scalars(select(User).where(User.is_admin.is_(True)).order_by(User.id)))
    if not admins:
        raise AuthError(409, "There must always be one administrator.")
    if len(admins) == 1:
        return
    keep = prefer_id if prefer_id and any(a.id == prefer_id for a in admins) else admins[0].id
    for admin in admins:
        if admin.id != keep:
            admin.is_admin = False
    db.flush()


# ---------------------------------------------------------------------------
# Signing in and out
# ---------------------------------------------------------------------------

_failures: dict[tuple[str, str], list[float]] = {}
_failures_lock = threading.Lock()

# token_hash -> (kid_user_id, admin_user_id, expires_at UTC datetime)
_admin_unlocks: dict[str, tuple[int, int, datetime]] = {}
_admin_unlocks_lock = threading.Lock()


def _recent_failures(key: tuple[str, str]) -> list[float]:
    cutoff = time.monotonic() - FAILED_LOGIN_WINDOW_SECONDS
    attempts = [t for t in _failures.get(key, []) if t > cutoff]
    if attempts:
        _failures[key] = attempts
    else:
        _failures.pop(key, None)
    if len(_failures) > 10_000:
        for other in [k for k, times in _failures.items() if not times or times[-1] <= cutoff]:
            del _failures[other]
    return attempts


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def login(
    db: Session, profile_id: int, address: str, *, pin: str | None = None, password: str | None = None
) -> tuple[str, CurrentUser, bool]:
    """Unlock a profile. PIN only when uses_pin; open profiles unlock on tap."""
    key = (f"profile:{profile_id}", address)
    with _failures_lock:
        if len(_recent_failures(key)) >= MAX_FAILED_LOGINS:
            raise AuthError(429, "Too many wrong tries. Wait 15 minutes and try again.")
    user = db.get(User, profile_id)
    # Always burn a hash slot so missing profiles take as long as a PIN check.
    if user is None:
        verify_password((pin or password or "x")[:PASSWORD_MAX_LENGTH], _DUMMY_HASH)
        with _failures_lock:
            _failures[key] = [*_recent_failures(key), time.monotonic()]
        raise AuthError(401, "Wrong PIN.")
    if user.is_kid or not user.uses_pin:
        # Kids' profiles are always open; adult open profiles unlock on tap.
        valid = True
        wrong_message = "Wrong PIN."
    else:
        secret = (pin or password or "").strip()[:PASSWORD_MAX_LENGTH]
        valid = verify_password(secret, user.password_hash)
        wrong_message = "Wrong PIN."
    if not valid:
        with _failures_lock:
            _failures[key] = [*_recent_failures(key), time.monotonic()]
        raise AuthError(401, wrong_message)
    with _failures_lock:
        _failures.pop(key, None)
    token = secrets.token_urlsafe(32)
    now = datetime.now(UTC)
    db.add(
        UserSession(token_hash=_token_hash(token), user_id=user.id, created_at=now, expires_at=now + SESSION_LIFETIME)
    )
    db.execute(delete(UserSession).where(UserSession.expires_at < now))
    db.commit()
    return token, _snapshot(user), False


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


def create_admin_unlock(db: Session, kid: CurrentUser, admin_profile_id: int, pin: str | None, address: str) -> str:
    """Unlock Admin search on a kids' profile. Admin PIN only if that admin uses one."""
    if not kid.is_kid:
        raise AuthError(409, "Admin search unlock is only for kids' profiles.")
    key = (f"admin-unlock:{admin_profile_id}", address)
    with _failures_lock:
        if len(_recent_failures(key)) >= MAX_FAILED_LOGINS:
            raise AuthError(429, "Too many wrong PINs. Wait 15 minutes and try again.")
    admin = db.get(User, admin_profile_id)
    if admin is None or not admin.is_admin:
        with _failures_lock:
            _failures[key] = [*_recent_failures(key), time.monotonic()]
        raise AuthError(401, "Wrong administrator PIN.")
    if admin.uses_pin:
        cleaned = (pin or "").strip()[:PASSWORD_MAX_LENGTH]
        if not verify_password(cleaned, admin.password_hash):
            with _failures_lock:
                _failures[key] = [*_recent_failures(key), time.monotonic()]
            raise AuthError(401, "Wrong administrator PIN.")
    with _failures_lock:
        _failures.pop(key, None)
    token = secrets.token_urlsafe(32)
    expires = datetime.now(UTC) + ADMIN_UNLOCK_LIFETIME
    with _admin_unlocks_lock:
        _admin_unlocks[_token_hash(token)] = (kid.id, admin.id, expires)
        # Drop expired entries so the dict can't grow without bound.
        now = datetime.now(UTC)
        for stale in [h for h, (_, _, exp) in _admin_unlocks.items() if exp < now]:
            del _admin_unlocks[stale]
    return token


def admin_unlock_active(token: str | None, kid: CurrentUser) -> bool:
    if not kid.is_kid or not token or len(token) > 100:
        return False
    digest = _token_hash(token)
    with _admin_unlocks_lock:
        row = _admin_unlocks.get(digest)
        if row is None:
            return False
        kid_id, _admin_id, expires = row
        if kid_id != kid.id or expires < datetime.now(UTC):
            _admin_unlocks.pop(digest, None)
            return False
        return True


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
    address: str,
    *,
    clear_pin: bool = False,
) -> CurrentUser:
    """Set or clear a profile PIN after an administrator confirms (PIN if they use one)."""
    key = (f"reset-pin:{admin_profile_id}", address)
    with _failures_lock:
        if len(_recent_failures(key)) >= MAX_FAILED_LOGINS:
            raise AuthError(429, "Too many wrong PINs. Wait 15 minutes and try again.")
    admin = db.get(User, admin_profile_id)
    target = db.get(User, profile_id)
    if admin is None or not admin.is_admin:
        with _failures_lock:
            _failures[key] = [*_recent_failures(key), time.monotonic()]
        raise AuthError(401, "Wrong administrator PIN.")
    if admin.uses_pin:
        cleaned_admin = (admin_pin or "").strip()[:PASSWORD_MAX_LENGTH]
        if not verify_password(cleaned_admin, admin.password_hash):
            with _failures_lock:
                _failures[key] = [*_recent_failures(key), time.monotonic()]
            raise AuthError(401, "Wrong administrator PIN.")
    if target is None:
        raise AuthError(404, "No such profile.")
    with _failures_lock:
        _failures.pop(key, None)
    if clear_pin or not (new_pin or "").strip():
        target.password_hash, target.uses_pin = _pin_or_open(None)
    else:
        target.password_hash = hash_password(check_new_pin(new_pin or ""))
        target.uses_pin = True
    db.execute(delete(UserSession).where(UserSession.user_id == target.id))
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
