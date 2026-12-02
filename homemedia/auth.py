"""Profiles, passwords and login sessions for the video app.

- Passwords and PINs are stored as scrypt hashes (slow on purpose, salted),
  never as the password itself.
- A login creates a random session token. The browser keeps it in an
  HttpOnly cookie (scripts on the page can't read it); the database only
  keeps a SHA-256 of it, so a copy of the database can't be used to log in.
- Requests that change something must send `X-Requested-With: homemedia`,
  which other websites can't add to a request, so they can't act as you.
- Wrong passwords and PINs count towards the same per-device limit as the
  music apps and the video share (security.LoginGuard).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
import secrets
import sqlite3
import time

from .scanner import now_iso

SESSION_COOKIE = "hm_session"
SESSION_DAYS = 30
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "homemedia"

KINDS = ("admin", "member", "kids")
MIN_PASSWORD = 8
PIN_RE = re.compile(r"^\d{4,8}$")
COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
PALETTE = ["#F2A541", "#7FB2FF", "#6EDBA8", "#FF8A7A", "#C8A2FF", "#FFD166"]

DEFAULT_SETTINGS = {
    "autoplay": True,
    "auto_skip_intro": False,
    "captions": True,
    "caption_style": "default",
    "cellular_quality": "auto",
    "audio_descriptions": False,
    "larger_text": False,
    "reduce_motion": False,
    "request_alerts": True,
}
SETTING_CHOICES = {
    "caption_style": ("default", "large", "high_contrast"),
    "cellular_quality": ("saver", "auto", "best"),
}

# scrypt cost: ~16 MB of memory and a few tens of milliseconds per check.
_N, _R, _P = 2**14, 8, 1


class AuthError(Exception):
    """Something the API reports as {"error": {"code", "message"}} with an HTTP status."""

    def __init__(self, status: int, code: str, message: str, headers: dict | None = None):
        super().__init__(message)
        self.status, self.code, self.message, self.headers = status, code, message, headers or {}


# ---------------------------------------------------------------- hashing

def hash_secret(secret: str) -> str:
    salt = secrets.token_bytes(16)
    digest = hashlib.scrypt(secret.encode(), salt=salt, n=_N, r=_R, p=_P, dklen=32)
    b64 = lambda b: base64.b64encode(b).decode()
    return f"scrypt${_N}${_R}${_P}${b64(salt)}${b64(digest)}"


def verify_secret(secret: str, stored: str | None) -> bool:
    if not stored or not secret:
        return False
    try:
        algo, n, r, p, salt, digest = stored.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(digest)
        got = hashlib.scrypt(secret.encode(), salt=base64.b64decode(salt), n=int(n), r=int(r),
                             p=int(p), dklen=len(expected))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(got, expected)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- profiles

def needs(row) -> str:
    """What logging in to this profile asks for: password, pin or nothing."""
    if row["password_hash"]:
        return "password"
    if row["pin_hash"]:
        return "pin"
    return "nothing"


def public_profile(row) -> dict:
    return {"id": row["id"], "name": row["name"], "color": row["color"], "kind": row["kind"]}


def settings_of(row) -> dict:
    try:
        saved = json.loads(row["settings"] or "{}")
    except ValueError:
        saved = {}
    return {**DEFAULT_SETTINGS, **{k: v for k, v in saved.items() if k in DEFAULT_SETTINGS}}


def clean_settings(changes) -> dict:
    if not isinstance(changes, dict):
        raise AuthError(400, "bad_request", "Settings must be an object.")
    out = {}
    for key, value in changes.items():
        if key not in DEFAULT_SETTINGS:
            raise AuthError(400, "bad_request", f"Unknown setting: {key}")
        if key in SETTING_CHOICES:
            if value not in SETTING_CHOICES[key]:
                raise AuthError(400, "bad_request", f"{key} must be one of: {', '.join(SETTING_CHOICES[key])}")
        elif not isinstance(value, bool):
            raise AuthError(400, "bad_request", f"{key} must be true or false.")
        out[key] = value
    return out


def check_password(password) -> str:
    if not isinstance(password, str) or len(password) < MIN_PASSWORD:
        raise AuthError(400, "weak_password", f"Passwords need at least {MIN_PASSWORD} characters.")
    return password


def check_pin(pin) -> str:
    if not isinstance(pin, str) or not PIN_RE.match(pin):
        raise AuthError(400, "bad_pin", "A PIN is 4 to 8 digits.")
    return pin


def validate_profile(kind: str, password_hash: str | None, pin_hash: str | None) -> None:
    if kind not in KINDS:
        raise AuthError(400, "bad_request", "kind must be admin, member or kids.")
    if kind == "admin" and not password_hash:
        raise AuthError(400, "weak_password", "Admin profiles need a password.")
    if kind == "member" and not (password_hash or pin_hash):
        raise AuthError(400, "weak_password", "Member profiles need a password or a PIN.")
    if kind == "kids" and password_hash:
        raise AuthError(400, "bad_request", "Kids profiles use a PIN or nothing, not a password.")


def create_profile(conn: sqlite3.Connection, name: str, kind: str, password: str | None = None,
                   pin: str | None = None, color: str | None = None) -> str:
    name = (name or "").strip()
    if not name or len(name) > 40:
        raise AuthError(400, "bad_request", "A name is 1 to 40 characters.")
    count = conn.execute("SELECT COUNT(*) FROM profiles").fetchone()[0]
    color = color or PALETTE[count % len(PALETTE)]
    if not COLOR_RE.match(color):
        raise AuthError(400, "bad_request", "color must look like #F2A541.")
    pw = hash_secret(check_password(password)) if password else None
    ph = hash_secret(check_pin(pin)) if pin else None
    validate_profile(kind, pw, ph)
    pid = "p" + secrets.token_hex(4)
    conn.execute(
        "INSERT INTO profiles (id, name, color, kind, password_hash, pin_hash, created) VALUES (?,?,?,?,?,?,?)",
        (pid, name, color, kind, pw, ph, now_iso()),
    )
    conn.commit()
    return pid


def update_profile(conn: sqlite3.Connection, pid: str, changes: dict) -> None:
    row = conn.execute("SELECT * FROM profiles WHERE id = ?", (pid,)).fetchone()
    if not row:
        raise AuthError(404, "not_found", "No such profile.")
    name = changes.get("name", row["name"])
    color = changes.get("color", row["color"])
    kind = changes.get("kind", row["kind"])
    pw, ph = row["password_hash"], row["pin_hash"]
    secrets_changed = False
    if "password" in changes:
        pw = hash_secret(check_password(changes["password"])) if changes["password"] else None
        secrets_changed = True
    if "pin" in changes:
        ph = hash_secret(check_pin(changes["pin"])) if changes["pin"] else None
        secrets_changed = True
    if not isinstance(name, str) or not name.strip() or len(name) > 40:
        raise AuthError(400, "bad_request", "A name is 1 to 40 characters.")
    if not isinstance(color, str) or not COLOR_RE.match(color):
        raise AuthError(400, "bad_request", "color must look like #F2A541.")
    validate_profile(kind, pw, ph)
    if row["kind"] == "admin" and kind != "admin" and _admin_count(conn) <= 1:
        raise AuthError(400, "last_admin", "There must always be at least one admin profile.")
    conn.execute(
        "UPDATE profiles SET name=?, color=?, kind=?, password_hash=?, pin_hash=? WHERE id=?",
        (name.strip(), color, kind, pw, ph, pid),
    )
    if secrets_changed or kind != row["kind"]:
        # A new password or role logs that profile out everywhere.
        conn.execute("DELETE FROM sessions WHERE profile_id = ?", (pid,))
    conn.commit()


def delete_profile(conn: sqlite3.Connection, pid: str) -> None:
    row = conn.execute("SELECT kind FROM profiles WHERE id = ?", (pid,)).fetchone()
    if not row:
        raise AuthError(404, "not_found", "No such profile.")
    if row["kind"] == "admin" and _admin_count(conn) <= 1:
        raise AuthError(400, "last_admin", "There must always be at least one admin profile.")
    conn.execute("DELETE FROM profiles WHERE id = ?", (pid,))
    conn.commit()


def _admin_count(conn) -> int:
    return conn.execute("SELECT COUNT(*) FROM profiles WHERE kind = 'admin'").fetchone()[0]


# ---------------------------------------------------------------- household PIN

def set_household_pin(conn, pin: str) -> None:
    conn.execute("INSERT INTO app_settings (key, value) VALUES ('household_pin', ?) "
                 "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (hash_secret(check_pin(pin)),))
    conn.commit()


def household_pin_hash(conn) -> str | None:
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'household_pin'").fetchone()
    return row["value"] if row else None


# ---------------------------------------------------------------- playback tickets
#
# GET /api/play hands out a ticket tied to the profile and the video; progress
# saves must bring it back. If someone switches profile while a video is still
# playing, the old player's saves no longer match the session and are refused,
# so watch progress can't land on the wrong profile.

TICKET_HOURS = 6


def _ticket_secret(conn) -> bytes:
    row = conn.execute("SELECT value FROM app_settings WHERE key = 'ticket_secret'").fetchone()
    if row is None:  # first use only: create it (a read otherwise, so saves never queue for this)
        conn.execute("INSERT OR IGNORE INTO app_settings (key, value) VALUES ('ticket_secret', ?)",
                     (secrets.token_hex(32),))
        conn.commit()
        row = conn.execute("SELECT value FROM app_settings WHERE key = 'ticket_secret'").fetchone()
    return row[0].encode()


def _ticket_sig(conn, pid: str, vid: str, expires: int) -> str:
    return hmac.new(_ticket_secret(conn), f"{pid}|{vid}|{expires}".encode(), hashlib.sha256).hexdigest()[:32]


def make_ticket(conn, pid: str, vid: str) -> str:
    expires = int(time.time()) + TICKET_HOURS * 3600
    return f"{expires}.{_ticket_sig(conn, pid, vid, expires)}"


TICKET_RE = re.compile(r"[0-9]{1,12}\.[0-9a-f]{32}", re.ASCII)


def ticket_ok(conn, ticket, pid: str, vid: str) -> bool:
    # Plain ASCII digits and hex only, so odd input is refused, never an error.
    if not isinstance(ticket, str) or not TICKET_RE.fullmatch(ticket):
        return False
    expires, sig = ticket.split(".")
    if int(expires) < time.time():
        return False
    return hmac.compare_digest(sig, _ticket_sig(conn, pid, vid, int(expires)))


# ---------------------------------------------------------------- sessions

def start_session(conn, pid: str) -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    conn.execute("DELETE FROM sessions WHERE expires < ?", (now,))
    conn.execute("INSERT INTO sessions (token_hash, profile_id, created, expires) VALUES (?,?,?,?)",
                 (_token_hash(token), pid, now, now + SESSION_DAYS * 86400))
    conn.commit()
    return token


def session_profile(conn, token: str | None):
    """The profile row for a session cookie, or None. Keeps active sessions alive."""
    if not token:
        return None
    th = _token_hash(token)
    row = conn.execute(
        "SELECT p.*, s.expires AS s_expires FROM sessions s JOIN profiles p ON p.id = s.profile_id "
        "WHERE s.token_hash = ?", (th,)).fetchone()
    now = time.time()
    if not row:
        return None
    if row["s_expires"] < now:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (th,))
        conn.commit()
        return None
    # Sliding expiry: renewed at most once a day, so it isn't a write per request.
    if row["s_expires"] - now < (SESSION_DAYS - 1) * 86400:
        conn.execute("UPDATE sessions SET expires = ? WHERE token_hash = ?", (now + SESSION_DAYS * 86400, th))
        conn.commit()
    return row


def end_session(conn, token: str | None) -> None:
    if token:
        conn.execute("DELETE FROM sessions WHERE token_hash = ?", (_token_hash(token),))
        conn.commit()
