"""Login protection shared by every way into the server.

LoginGuard slows down password guessing: after too many failed logins from one
address in a short time, that address is blocked for a while. It is used by the
music API, the status page and the video share.

Behind a reverse proxy on the same machine (for example `tailscale serve`),
uvicorn takes the real client address from X-Forwarded-For, so each device is
still counted separately.
"""

from __future__ import annotations

import threading
import time


class LoginGuard:
    def __init__(self, max_failures: int = 10, window_seconds: int = 900, block_seconds: int = 900):
        self.max_failures = max_failures
        self.window = window_seconds
        self.block = block_seconds
        self._failures: dict[str, list[float]] = {}
        self._blocked_until: dict[str, float] = {}
        self._lock = threading.Lock()

    def blocked_for(self, ip: str) -> int:
        """Seconds this address is still blocked for (0 = not blocked)."""
        now = time.monotonic()
        with self._lock:
            until = self._blocked_until.get(ip, 0)
            if until <= now:
                self._blocked_until.pop(ip, None)
                return 0
            return int(until - now) + 1

    def failure(self, ip: str) -> None:
        now = time.monotonic()
        with self._lock:
            recent = [t for t in self._failures.get(ip, []) if now - t < self.window]
            recent.append(now)
            if len(recent) >= self.max_failures:
                self._blocked_until[ip] = now + self.block
                recent = []
            self._failures[ip] = recent
            # Keep memory bounded if many addresses try.
            if len(self._failures) > 10_000:
                self._failures = {k: v for k, v in self._failures.items() if v and now - v[-1] < self.window}

    def success(self, ip: str) -> None:
        with self._lock:
            self._failures.pop(ip, None)


def client_ip(request) -> str:
    return request.client.host if request.client else "unknown"


def minutes(seconds: int) -> str:
    m = max(1, round(seconds / 60))
    return f"{m} minute{'s' if m != 1 else ''}"


SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Content-Security-Policy": "frame-ancestors 'none'",
}
