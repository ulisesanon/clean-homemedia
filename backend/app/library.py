"""Keeping the library up to date by itself (no "Scan" button needed).

Three things trigger a scan (see indexer.py for what a scan does):

1. Startup: one scan as soon as the backend starts.
2. Changes in the media folder: the operating system tells us when files
   appear, change or disappear ("file watching", via the watchfiles library).
   We wait until things have been quiet for a few seconds, so copying a big
   file in triggers one scan when it's done, not hundreds while it copies.
3. A timer (every LIBRARY_RESCAN_SECONDS, default 10 minutes), as a safety
   net. Some drives never report changes: network shares (NAS), and Windows
   drives seen from WSL2 or Docker Desktop (e.g. /mnt/d). The timer catches
   those. Re-checking is cheap: unchanged files aren't opened again.

Scans never overlap: requests that arrive while one runs are combined into
one more scan afterwards. After each scan, follow-up work runs (fetching
posters and details for new videos, marking requested titles as arrived),
registered with after_scan().

The web page asks GET /api/library/status every so often; its "generation"
number goes up whenever the library changed, so the page knows when to
reload the list.
"""

import asyncio
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

import anyio

from app.db import SessionLocal
from app.indexer import MEDIA_DIR, SUBTITLE_EXTENSIONS, VIDEO_EXTENSIONS, scan_media

logger = logging.getLogger("uvicorn.error")


def _seconds(name: str, default: int, minimum: int) -> int:
    value = os.environ.get(name, "").strip()
    try:
        return max(minimum, int(value)) if value else default
    except ValueError:
        logger.warning("%s=%r isn't a whole number; using %d", name, value, default)
        return default


RESCAN_SECONDS = _seconds("LIBRARY_RESCAN_SECONDS", 600, 30)
# Wait this long after the last file change before scanning.
QUIET_SECONDS = 5
# Set LIBRARY_WATCH=false to rely on the timer only (e.g. if the system's
# limit on watched folders is reached with a huge library).
WATCH_ENABLED = os.environ.get("LIBRARY_WATCH", "true").strip().lower() not in ("0", "false", "no", "off")

_RELEVANT = VIDEO_EXTENSIONS | SUBTITLE_EXTENSIONS

# What the page sees (GET /api/library/status).
status: dict = {
    "scanning": False,
    "generation": 0,  # goes up whenever the library changed
    "last_scan_started": None,
    "last_scan_finished": None,
    "last_summary": None,
    "watching_folder": False,
    "rescan_seconds": RESCAN_SECONDS,
}

_after_scan: list[Callable[[dict], None]] = []
_wake = asyncio.Event()


def after_scan(task: Callable[[dict], None]) -> None:
    """Register follow-up work, run (in a worker thread) after every scan with its summary."""
    _after_scan.append(task)


def request_scan() -> None:
    """Ask for a scan soon (several requests in a row become one scan)."""
    _wake.set()


_loop: asyncio.AbstractEventLoop | None = None


def request_scan_from_thread() -> None:
    """request_scan() for code running in a worker thread (e.g. a webhook endpoint)."""
    if _loop is not None:
        _loop.call_soon_threadsafe(_wake.set)


def _bump_generation() -> None:
    """New videos were saved partway through a scan: let the page reload its list."""
    status["generation"] += 1


def _scan_and_follow_up() -> dict:
    with SessionLocal() as db:
        summary = scan_media(db, on_commit=_bump_generation)
    for task in _after_scan:
        try:
            task(summary)
        except Exception:  # follow-up work must never stop the library from updating
            logger.exception("Library: follow-up work after a scan failed")
    return summary


async def _scanner() -> None:
    """Runs scans one at a time, whenever asked (and on the timer)."""
    while True:
        # Cleared *before* scanning: a request that arrives during this scan
        # (a file that finished copying after the list was made) stays
        # pending and causes one more scan right after (found by a Greptile review).
        _wake.clear()
        status["scanning"] = True
        status["last_scan_started"] = datetime.now(UTC).isoformat()
        try:
            summary = await anyio.to_thread.run_sync(_scan_and_follow_up)
            if any(summary.get(key) for key in ("added", "updated", "renamed", "missing", "removed")):
                status["generation"] += 1
                logger.info(
                    "Library: %d added, %d updated, %d renamed, %d missing, %d removed (%d files)",
                    summary["added"],
                    summary["updated"],
                    summary.get("renamed", 0),
                    summary.get("missing", 0),
                    summary["removed"],
                    summary["files_found"],
                )
            status["last_summary"] = summary
        except Exception:
            logger.exception("Library: scan failed; will try again later")
        finally:
            status["scanning"] = False
            status["last_scan_finished"] = datetime.now(UTC).isoformat()
        # Sleep until asked again, or until the timer says it's time.
        with anyio.move_on_after(RESCAN_SECONDS):
            await _wake.wait()


async def _watcher() -> None:
    """Asks for a scan when video or subtitle files change in the media folder."""
    if not WATCH_ENABLED:
        return
    try:
        from watchfiles import awatch  # comes with uvicorn[standard]
    except ImportError:
        logger.warning("Library: watchfiles isn't installed; relying on the timer")
        return
    root = Path(MEDIA_DIR)
    while True:
        try:
            status["watching_folder"] = True
            # debounce: changes are collected until QUIET_SECONDS pass with none.
            async for changes in awatch(root, debounce=QUIET_SECONDS * 1000, step=500, recursive=True):
                if any(Path(path).suffix.lower() in _RELEVANT or not Path(path).suffix for _, path in changes):
                    request_scan()
        except Exception as error:
            # e.g. the folder isn't there yet, or the system's watch limit
            # was reached. The timer keeps the library updated meanwhile.
            status["watching_folder"] = False
            logger.warning("Library: can't watch %s for changes (%s); retrying in 60 s", root, error)
            await asyncio.sleep(60)


async def run() -> None:
    """Start the scanner and the folder watcher (call once, at backend startup)."""
    global _loop
    _loop = asyncio.get_running_loop()
    async with anyio.create_task_group() as tasks:
        tasks.start_soon(_scanner)
        tasks.start_soon(_watcher)
