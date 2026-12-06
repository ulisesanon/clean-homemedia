"""Sign-in, profiles (one account per person) and the kids' lock.

How it works:

- First start: there are no accounts yet, so the web page asks you to create
  the first one (the administrator). After that, that page is gone for good.
- Signing in: the server checks the password and gives the browser a long
  random "session token" in a cookie. The cookie is HttpOnly (the page's own
  scripts can't read it, so a malicious script couldn't steal it) and
  SameSite=Lax (other websites can't use it). Only a hash of the token is
  stored, so a copy of the database can't be used to sign in.
- Passwords: never stored. Only a scrypt hash is kept: a slow, salted,
  memory-hungry fingerprint (OWASP's recommended settings), so even a stolen
  database doesn't reveal passwords. Repeated wrong passwords are slowed
  down: after 10 failures in 15 minutes, that account (from that address)
  has to wait.
- Profiles: every person has their own account, with their own watch
  progress, "watched" marks and hidden videos. The administrator adds and
  removes people.
- Kids' lock: a kid account only sees titles whose age rating is at or below
  its level. Titles without a known rating (no TMDB details) are hidden from
  kids, because "unknown" might be anything. This is checked by the server
  for every list, search and video request, not just hidden on the page.
  Kids also can't use Live TV (channels have no ratings) or request titles.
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

from app.models import KnownDevice, User, UserSession, WatchProgress

SESSION_COOKIE = "hm_session"
SESSION_LIFETIME = timedelta(days=30)
# A browser that signed in once stays "known" to that account this long
# (renewed at each sign-in). See login().
DEVICE_COOKIE = "hm_devices"
DEVICE_LIFETIME = timedelta(days=365)
MAX_DEVICE_TOKENS = 10  # accounts remembered per browser (a shared TV has several)

USERNAME_PATTERN = re.compile(r"^[a-z0-9._-]{2,50}$")
PASSWORD_MIN_LENGTH = 8
PASSWORD_MAX_LENGTH = 256

# scrypt settings recommended by OWASP's Password Storage Cheat Sheet
# (N=2^17, r=8, p=1): about 128 MB of memory and a fraction of a second per
# check, which makes guessing passwords from a stolen database very slow.
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P = 2**17, 8, 1
_SCRYPT_MAXMEM = 256 * 1024 * 1024
# Each check uses ~128 MB for a moment, so only two run at once: a flood of
# sign-in attempts then waits in line instead of using up the server's memory.
# Waiting in line is capped too: a request that can't get a slot within a few
# seconds is refused (429), so a flood can't tie up all the server's worker
# threads and freeze everything else (found by a Greptile review).
_hash_slots = threading.BoundedSemaphore(2)
HASH_WAIT_SECONDS = 2


class _HashSlot:
    def __enter__(self):
        if not _hash_slots.acquire(timeout=HASH_WAIT_SECONDS):
            raise AuthError(429, "Too many sign-ins at once. Try again in a moment.")

    def __exit__(self, *_exc):
        _hash_slots.release()


# Login throttling: at most this many wrong passwords per window, counted
# per account, not per network address. Behind Docker and Tailscale every
# visitor arrives from the same address (the container gateway), so counting
# by address either locked the whole household out of an account or, if the
# address came from a forwarded header, could be faked to guess forever.
#
# So that someone guessing can't lock the owner out, browsers that have
# signed in to the account before ("known devices", OWASP's device-cookie
# defence) are counted separately: each gets its own limit and ignores the
# account-wide one. A stranger's guesses only lock out other strangers.
# Password checks are slow and limited to two at a time (_HashSlot), so
# guessing stays slow either way.
MAX_FAILED_LOGINS = 10
FAILED_LOGIN_WINDOW_SECONDS = 15 * 60

# Age ratings and their kids'-lock level (US ratings, as TMDB reports them).
#   1: for everyone / little kids   2: parental guidance
#   3: teens (PG-13, TV-14)         4: adults only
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
        }


def _snapshot(user: User) -> CurrentUser:
    return CurrentUser(user.id, user.username, user.display_name, user.is_admin, user.is_kid, user.max_rating_level)


# ---------------------------------------------------------------------------
# Passwords
# ---------------------------------------------------------------------------


def hash_password(password: str) -> str:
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
    # compare_digest takes the same time whether the first or last byte
    # differs, so timing can't reveal how close a guess was.
    return hmac.compare_digest(actual, expected)


# A real hash to check against when the account doesn't exist, so "no such
# account" takes as long as "wrong password" and doesn't reveal which names exist.
_DUMMY_HASH = hash_password(secrets.token_urlsafe(16))


def check_new_password(password: str) -> None:
    if not PASSWORD_MIN_LENGTH <= len(password) <= PASSWORD_MAX_LENGTH:
        raise AuthError(422, f"Passwords must be {PASSWORD_MIN_LENGTH} to {PASSWORD_MAX_LENGTH} characters long.")


def normalize_username(username: str) -> str:
    name = username.strip().lower()
    if not USERNAME_PATTERN.match(name):
        raise AuthError(422, "Usernames are 2 to 50 letters, numbers, dots, dashes or underscores.")
    return name


def _clean_display_name(name: str | None, fallback: str) -> str:
    name = " ".join((name or "").split())[:50]
    return name or fallback


# ---------------------------------------------------------------------------
# Accounts
# ---------------------------------------------------------------------------


def has_users(db: Session) -> bool:
    return db.scalar(select(func.count()).select_from(User)) > 0


# First-start setup code. Until the first account exists, anyone who can
# reach the server could otherwise create the administrator account, so
# creating it also needs this code. It's made fresh each time the backend
# starts and is only printed in the backend's log (see main.py), which only
# whoever runs the server can read: `docker compose logs backend`.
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


def create_first_admin(
    db: Session, username: str, password: str, display_name: str | None, setup_code: str, address: str
) -> CurrentUser:
    """Create the very first account (an administrator). Needs the setup code
    from the backend's log; refused once any account exists."""
    if has_users(db):
        raise AuthError(409, "The first account has already been created. Sign in instead.")
    _check_setup_code(setup_code, address)
    name = normalize_username(username)
    check_new_password(password)
    # An advisory lock makes two simultaneous "first account" requests take
    # turns, so only one of them can succeed.
    db.execute(text("SELECT pg_advisory_xact_lock(726354)"))
    if has_users(db):
        raise AuthError(409, "The first account has already been created. Sign in instead.")
    user = User(
        username=name,
        display_name=_clean_display_name(display_name, name),
        password_hash=hash_password(password),
        is_admin=True,
        is_kid=False,
        max_rating_level=4,
        created_at=datetime.now(UTC),
    )
    db.add(user)
    db.flush()
    # Watch progress saved before accounts existed becomes this person's.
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
    username: str,
    password: str,
    display_name: str | None,
    is_admin: bool,
    is_kid: bool,
    max_rating_level: int,
) -> CurrentUser:
    name = normalize_username(username)
    check_new_password(password)
    if db.scalar(select(User.id).where(User.username == name)) is not None:
        raise AuthError(409, "That username is taken.")
    user = User(
        username=name,
        display_name=_clean_display_name(display_name, name),
        password_hash=hash_password(password),
        is_admin=is_admin and not is_kid,  # a kid can't be an administrator
        is_kid=is_kid,
        max_rating_level=max_rating_level if is_kid else 4,
        created_at=datetime.now(UTC),
    )
    db.add(user)
    db.commit()
    return _snapshot(user)


def list_users(db: Session) -> list[dict]:
    return [_snapshot(u).as_dict() for u in db.scalars(select(User).order_by(User.id))]


def _locked_user(db: Session, user_id: int) -> User | None:
    """The account's row, locked until commit and freshly read (not a cached
    copy), so password changes and resets for one account take turns.

    FOR NO KEY UPDATE (key_share): it still makes changes take turns, but
    doesn't block the key check of a sign-in being saved for this account
    at the same moment, which could otherwise deadlock (CodeRabbit)."""
    return db.scalar(
        select(User).where(User.id == user_id).with_for_update(key_share=True).execution_options(populate_existing=True)
    )


def update_user(db: Session, actor: CurrentUser, user_id: int, changes: dict) -> CurrentUser:
    # A password reset locks the row: it then waits for (and cleans up after)
    # someone changing their own password at the same moment (CodeRabbit).
    user = _locked_user(db, user_id) if changes.get("password") else db.get(User, user_id)
    if user is None:
        raise AuthError(404, "No such account.")
    if "display_name" in changes and changes["display_name"] is not None:
        user.display_name = _clean_display_name(changes["display_name"], user.username)
    if changes.get("password"):
        check_new_password(changes["password"])
        user.password_hash = hash_password(changes["password"])
        # A new password signs that person out everywhere else, and no
        # browser counts as a known device any more (see login()).
        db.execute(delete(UserSession).where(UserSession.user_id == user.id))
        db.execute(delete(KnownDevice).where(KnownDevice.user_id == user.id))
    if "is_kid" in changes and changes["is_kid"] is not None:
        user.is_kid = changes["is_kid"]
    if "max_rating_level" in changes and changes["max_rating_level"] is not None:
        user.max_rating_level = changes["max_rating_level"]
    if "is_admin" in changes and changes["is_admin"] is not None:
        if user.id == actor.id and not changes["is_admin"]:
            raise AuthError(409, "You can't remove your own administrator rights.")
        user.is_admin = changes["is_admin"]
    if user.is_kid:
        user.is_admin = False
    else:
        user.max_rating_level = 4
    _keep_an_admin(db)
    db.commit()
    return _snapshot(user)


def change_own_password(
    db: Session, user: CurrentUser, current_password: str, new_password: str, display_name: str | None = None
) -> tuple[CurrentUser, str, str]:
    """Change your own password; needs the current one, so a browser someone
    left signed in can't be used to take the account over. Kids can't (an
    adult manages their password). Every other browser is signed out; this
    one gets a fresh sign-in and known-device token: (person, session token,
    device token). Everything is saved in one go, under a lock on the
    account's row, so a reset or second change at the same moment can't leave
    a sign-in that should have ended."""
    if user.is_kid:
        raise AuthError(403, "Ask an adult to change your password.")
    check_new_password(new_password)
    key = ("current password", str(user.id))
    with _failures_lock:
        if len(_recent_failures(key)) >= MAX_FAILED_LOGINS:
            raise AuthError(429, "Too many wrong passwords. Wait 15 minutes and try again.")
    row = _locked_user(db, user.id)
    if row is None:
        raise AuthError(404, "No such account.")
    if row.is_kid:  # made a kid since this request started
        db.rollback()
        raise AuthError(403, "Ask an adult to change your password.")
    # Checked against the password as it is now, after any change that got here first.
    if not verify_password(current_password[:PASSWORD_MAX_LENGTH], row.password_hash):
        db.rollback()  # release the lock
        with _failures_lock:
            _failures[key] = [*_recent_failures(key), time.monotonic()]
        raise AuthError(403, "Your current password isn't right.")
    with _failures_lock:
        _failures.pop(key, None)
    row.password_hash = hash_password(new_password)
    if display_name is not None:
        row.display_name = _clean_display_name(display_name, row.username)
    db.execute(delete(UserSession).where(UserSession.user_id == row.id))
    db.execute(delete(KnownDevice).where(KnownDevice.user_id == row.id))
    token, device_token = _start_session(db, row.id, None)
    db.commit()
    assert device_token is not None  # always new: the password change forgot every device
    return _snapshot(row), token, device_token


def start_session(db: Session, user_id: int) -> tuple[str, str | None]:
    """Sign in a person who just proved who they are some other way (the
    first-start setup code): no wrong-password count applies."""
    token, device_token = _start_session(db, user_id, None)
    db.commit()
    return token, device_token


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


def delete_user(db: Session, actor: CurrentUser, user_id: int) -> None:
    if user_id == actor.id:
        raise AuthError(409, "You can't delete your own account.")
    user = db.get(User, user_id)
    if user is None:
        raise AuthError(404, "No such account.")
    db.delete(user)  # their sessions, progress and hidden list go with it (CASCADE)
    db.flush()
    _keep_an_admin(db)
    db.commit()


def _keep_an_admin(db: Session) -> None:
    db.flush()
    if db.scalar(select(func.count()).select_from(User).where(User.is_admin.is_(True))) == 0:
        raise AuthError(409, "There must always be at least one administrator.")


# ---------------------------------------------------------------------------
# Signing in and out
# ---------------------------------------------------------------------------

_failures: dict[tuple[str, str], list[float]] = {}
_failures_lock = threading.Lock()


def _recent_failures(key: tuple[str, str]) -> list[float]:
    """Recent failed attempts for one (account, address); expired entries are forgotten.

    Entries with nothing recent are removed, so someone trying thousands of
    made-up names can't make this list (and the server's memory) grow for ever.
    """
    cutoff = time.monotonic() - FAILED_LOGIN_WINDOW_SECONDS
    attempts = [t for t in _failures.get(key, []) if t > cutoff]
    if attempts:
        _failures[key] = attempts
    else:
        _failures.pop(key, None)
    if len(_failures) > 10_000:  # rare: tidy up everyone's expired entries
        for other in [k for k, times in _failures.items() if not times or times[-1] <= cutoff]:
            del _failures[other]
    return attempts


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _known_device(db: Session, user: User | None, device_tokens: list[str]) -> KnownDevice | None:
    """The browser's known-device entry for this account, if it has a valid one."""
    if user is None or not device_tokens:
        return None
    hashes = [_token_hash(t) for t in device_tokens if 0 < len(t) <= 100]
    return db.scalar(
        select(KnownDevice).where(
            KnownDevice.user_id == user.id,
            KnownDevice.token_hash.in_(hashes),
            KnownDevice.expires_at > datetime.now(UTC),
        )
    )


def login(
    db: Session, username: str, password: str, device_tokens: list[str] | None = None
) -> tuple[str, CurrentUser, str | None]:
    """Check a password; on success return a new session token (for the cookie),
    the person, and a new known-device token for this browser (None if it
    already had one; it's renewed instead)."""
    name = username.strip().lower()[:50]
    user = db.scalar(select(User).where(User.username == name))
    device = _known_device(db, user, device_tokens or [])
    # A known device has its own count; everyone else shares the account's.
    key = ("device", str(device.id)) if device else ("account", name)
    with _failures_lock:
        if len(_recent_failures(key)) >= MAX_FAILED_LOGINS:
            raise AuthError(
                429,
                "Too many wrong passwords for this account. Wait 15 minutes, or sign in "
                "on a device that has signed in to it before.",
            )
    # Always run one password check, even for unknown names (see _DUMMY_HASH).
    valid = verify_password(password[:PASSWORD_MAX_LENGTH], user.password_hash if user else _DUMMY_HASH)
    if user is None or not valid:
        with _failures_lock:
            _failures[key] = [*_recent_failures(key), time.monotonic()]
        raise AuthError(401, "Wrong username or password.")
    with _failures_lock:
        _failures.pop(key, None)
    # The password may have been changed while it was being checked. Read it
    # again under a shared lock (which waits for a change being saved): if it
    # differs, this sign-in used the old password and must not leave a
    # session or known device behind (CodeRabbit).
    current_hash = db.scalar(
        select(User.password_hash)
        .where(User.id == user.id)
        .with_for_update(read=True)
        .execution_options(populate_existing=True)
    )
    if current_hash != user.password_hash:
        db.rollback()
        raise AuthError(401, "Wrong username or password.")
    token, new_device_token = _start_session(db, user.id, device)
    db.commit()
    return token, _snapshot(user), new_device_token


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
