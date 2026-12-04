"""The media scanner ("indexer").

How the pieces fit together:
1. The scanner walks through the media folder (MEDIA_DIR, "/media" in the
   container) looking for video files.
2. For each one it runs ffprobe, a tool that comes with FFmpeg. ffprobe
   opens the file and reports what's inside: how long it is, its picture
   size, and how its video and sound are encoded ("codecs").
3. Those facts are saved as one row per file in the PostgreSQL catalog
   (see models.py). A file that was scanned before gets its row updated,
   so scanning again never creates duplicates.
4. Videos that have disappeared from the folder are taken out of the
   catalog, unless the folder looks empty (see remove_missing_files).

The scanner only reads your files. It never changes, moves or deletes them,
and the media folder is mounted read-only anyway.
"""

import json
import math
import os
import stat
import subprocess
import threading
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import MediaItem

MEDIA_DIR = os.environ.get("MEDIA_DIR", "/media")

# File types treated as videos. Anything else is ignored.
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm"}

# Longest time ffprobe may spend on one file. A damaged file can make it hang;
# after this many seconds we give up on that file and move on.
FFPROBE_TIMEOUT_SECONDS = 15

# Most of ffprobe's answer we will read for one file (1 MiB). A normal answer
# is a few hundred bytes; anything bigger is skipped instead of filling memory.
FFPROBE_MAX_OUTPUT_BYTES = 1024 * 1024


def safe_text(text: str) -> str:
    """Make text safe to show on the web page.

    A file name can contain bytes that aren't valid text (possible on drives
    formatted on Linux or Windows). Those are shown as "?" instead of
    crashing the scan's reply.
    """
    return text.encode("utf-8", "replace").decode("utf-8")


def find_video_files(media_root: Path) -> tuple[list[Path], list[str]]:
    """List every video file inside the media folder, including subfolders.

    Skips hidden files and folders (names starting with "."), which includes
    the "._something" and ".DS_Store" files macOS leaves behind on drives.
    Also skips anything (such as a shortcut/symlink) that actually points
    outside the media folder, and lists each real file only once even if
    several shortcuts point to it.

    Also returns the folders that couldn't be opened (for example no
    permission, or a network drive that dropped out), so the scan knows the
    list of files may be incomplete.
    """
    found: set[Path] = set()
    unreadable: list[str] = []

    def note_unreadable(error: OSError) -> None:
        unreadable.append(safe_text(str(error.filename or media_root)))

    for folder, subfolders, files in os.walk(media_root, onerror=note_unreadable):
        # Don't go into hidden folders. Changing the list in place tells
        # os.walk to skip them.
        subfolders[:] = [name for name in subfolders if not name.startswith(".")]

        for name in files:
            if name.startswith("."):
                continue
            if Path(name).suffix.lower() not in VIDEO_EXTENSIONS:
                continue
            real_path = (Path(folder) / name).resolve()
            if not real_path.is_relative_to(media_root):
                continue
            found.add(real_path)
    return sorted(found), unreadable


def open_inside_root(root_fd: int, relative_path: str) -> int:
    """Open a video for reading and return the open file handle (a number).

    The file is reached one folder at a time, starting from the already-open
    media folder, and no step is allowed to follow a symlink (shortcut). If
    someone swaps a folder or the file for a shortcut after the scan listed
    it, the open fails instead of reaching a file outside the media folder.
    The returned handle always refers to the exact file that was checked, so
    later reads and size checks cannot be redirected by renaming things.

    The caller must close the returned handle. Raises OSError on failure.
    """
    parts = Path(relative_path).parts
    if not parts:
        raise OSError("empty file path")
    current = root_fd
    try:
        for part in parts[:-1]:
            next_fd = os.open(
                part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current
            )
            if current != root_fd:
                os.close(current)
            current = next_fd
        # O_NONBLOCK stops a swapped-in named pipe from hanging the scan.
        file_fd = os.open(
            parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=current
        )
    finally:
        if current != root_fd:
            os.close(current)
    if not stat.S_ISREG(os.fstat(file_fd).st_mode):
        os.close(file_fd)
        raise OSError("not a regular file")
    return file_fd


def run_ffprobe(path: Path, fd: int | None = None) -> dict:
    """Ask ffprobe what's inside a file. Returns its answer as a dictionary.

    When `fd` (an already-open file handle) is given, ffprobe reads that exact
    open file instead of looking the name up again, so the file cannot be
    swapped for another one between the safety check and the read.

    Raises an error if ffprobe fails, takes too long, or returns nonsense;
    the caller records that as a skipped file.
    """
    target = f"/dev/fd/{fd}" if fd is not None else str(path)
    # We use Popen instead of subprocess.run(capture_output=True) because run()
    # collects ALL of ffprobe's output in memory with no size limit. With Popen
    # we can read the output ourselves and stop at a fixed number of bytes.
    process = subprocess.Popen(
        [
            "ffprobe",
            # Only read local files: a fake "video" (really a playlist of web
            # links) can't make ffprobe fetch addresses on the internet or
            # your network. FFmpeg already limits this by default; this makes
            # it explicit and a bit stricter (from a Greptile security review).
            "-protocol_whitelist", "file",
            "-v", "quiet",
            "-print_format", "json",
            # Ask only for the few facts we store (see parse_probe), so a file
            # stuffed with huge tags or descriptions can't produce a huge answer.
            "-show_entries",
            (
                "format=format_name,duration"
                ":stream=codec_type,codec_name,width,height,duration"
                ":stream_disposition=attached_pic"
            ),
            target,
        ],
        # Let ffprobe inherit the open file handle (and only that one).
        pass_fds=(fd,) if fd is not None else (),
        # ffprobe never needs keyboard input, so give it none.
        stdin=subprocess.DEVNULL,
        # We read the answer from this pipe ourselves, with a size limit.
        stdout=subprocess.PIPE,
        # Error text is not used (the caller only needs "it failed"). Discarding
        # it also avoids a second, unbounded buffer and a full-pipe stall.
        stderr=subprocess.DEVNULL,
    )

    # Popen has no built-in timeout like subprocess.run(timeout=...) had, so we
    # keep the 15-second limit with a timer. When it fires it kills ffprobe,
    # which closes the pipe and unblocks the read below. The event records that
    # this happened, so we can report a timeout rather than a generic failure.
    timed_out = threading.Event()

    def stop_for_timeout() -> None:
        timed_out.set()
        process.kill()

    timer = threading.Timer(FFPROBE_TIMEOUT_SECONDS, stop_for_timeout)
    timer.start()
    try:
        # Read at most one byte more than the limit, so memory use stays small
        # however much ffprobe tries to print.
        output = process.stdout.read(FFPROBE_MAX_OUTPUT_BYTES + 1)
        # Getting the extra byte means ffprobe had more to say than we allow.
        too_big = len(output) > FFPROBE_MAX_OUTPUT_BYTES
        if too_big:
            # Stop ffprobe right away instead of letting it keep writing.
            process.kill()
    finally:
        # Always clean up, even if reading failed: stop the timer, make sure
        # ffprobe is not left running, close our end of the pipe, and collect
        # the finished process so it doesn't linger as a zombie.
        timer.cancel()
        process.kill()  # no-op if it already finished
        process.stdout.close()
        process.wait()

    # Check the problems in order of cause: a timeout or oversized answer also
    # leaves a non-zero exit code (we killed it), so they must be checked
    # before the exit code to give the right reason for skipping the file.
    if timed_out.is_set():
        # Same error type subprocess.run(timeout=...) raised before, so the
        # caller's handling doesn't change.
        raise subprocess.TimeoutExpired("ffprobe", FFPROBE_TIMEOUT_SECONDS)
    if too_big:
        raise ValueError("ffprobe's answer for this file was unreasonably large, so the file was skipped")
    if process.returncode != 0:
        raise ValueError("ffprobe could not read this file (it may be damaged or not a video)")
    # output is bytes now (no text=True); json.loads accepts bytes. At this
    # point it is guaranteed to be at most FFPROBE_MAX_OUTPUT_BYTES long.
    return json.loads(output or b"{}")


def _to_float(value: object) -> float | None:
    """Turn ffprobe's text into a number; "N/A", empty or missing become None.

    "nan" and "inf" (not real numbers) also become None, because they can't
    be sent to the web page and would break the library list.
    """
    try:
        number = float(value)  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) else None


def _to_int(value: object) -> int | None:
    number = _to_float(value)
    return int(number) if number is not None else None


def parse_probe(probe: dict) -> dict:
    """Pick out the facts we store from ffprobe's answer.

    Every value is read carefully: a missing audio track, or a value
    reported as "N/A", becomes empty (None) instead of crashing the scan.
    """
    streams = probe.get("streams") or []
    fmt = probe.get("format") or {}

    # Use the first video track and the first audio track. Cover art inside
    # a file shows up as a "video" track too, so it's left out.
    video = next(
        (
            s for s in streams
            if s.get("codec_type") == "video"
            and not (s.get("disposition") or {}).get("attached_pic")
        ),
        None,
    )
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if video is None:
        raise ValueError("no video track found")

    # Duration is usually on the file as a whole, sometimes only on the track.
    duration = _to_float(fmt.get("duration"))
    if duration is None:
        duration = _to_float(video.get("duration"))

    return {
        "container_format": fmt.get("format_name") or None,
        "duration_seconds": duration,
        "video_codec": video.get("codec_name") or None,
        "audio_codec": (audio or {}).get("codec_name") or None,
        "width": _to_int(video.get("width")),
        "height": _to_int(video.get("height")),
    }


def title_from_filename(path: Path) -> str:
    """Make a readable title from a file name: "My.Movie_2020.mkv" -> "My Movie 2020"."""
    title = path.stem.replace(".", " ").replace("_", " ")
    return " ".join(title.split()) or path.name


def scan_media(db: Session) -> dict:
    """Scan the media folder and update the catalog. Returns a summary.

    Each file is handled on its own: if one is damaged, it's listed under
    "errors" and counted as "skipped", and the scan carries on with the rest.
    "removed" counts catalog entries whose file is gone from the folder.
    """
    media_root = Path(MEDIA_DIR).resolve()
    # Hold the media folder open for the whole scan. Every file is then opened
    # relative to this handle without following shortcuts (see open_inside_root).
    try:
        root_fd = os.open(media_root, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        root_fd = None
    try:
        return _scan_media(db, media_root, root_fd)
    finally:
        if root_fd is not None:
            os.close(root_fd)


def _scan_media(db: Session, media_root: Path, root_fd: int | None) -> dict:
    summary = {"files_found": 0, "added": 0, "updated": 0, "skipped": 0, "removed": 0, "errors": []}

    if root_fd is None or not media_root.is_dir():
        summary["errors"].append({"file": str(media_root), "error": "media folder not found"})
        return summary

    files, unreadable_folders = find_video_files(media_root)
    summary["files_found"] = len(files)
    for folder in unreadable_folders:
        summary["errors"].append({"file": folder, "error": "couldn't open this folder"})

    for path in files:
        relative_path = str(path.relative_to(media_root))
        if safe_text(relative_path) != relative_path:
            # The database can only store proper text, so this file can't be
            # added until it's renamed.
            summary["skipped"] += 1
            summary["errors"].append(
                {"file": safe_text(relative_path), "error": "file name has unusual characters; rename it to add it"}
            )
            continue
        try:
            # Open the file once, without following shortcuts, and use that
            # same open file for both ffprobe and the size. A name looked up
            # again later could point somewhere else by then.
            file_fd = open_inside_root(root_fd, relative_path)
            try:
                facts = parse_probe(run_ffprobe(path, fd=file_fd))
                size_bytes = os.fstat(file_fd).st_size
            finally:
                os.close(file_fd)
            values = {
                "title": title_from_filename(path),
                "file_size_bytes": size_bytes,
                "last_scanned_at": datetime.now(UTC),
                **facts,
            }

            # A "savepoint" lets us undo just this one file's changes if
            # saving it fails, without losing the files saved before it.
            with db.begin_nested():
                item = db.scalar(select(MediaItem).where(MediaItem.file_path == relative_path))
                is_new = item is None
                if is_new:
                    db.add(MediaItem(file_path=relative_path, **values))
                else:
                    for key, value in values.items():
                        setattr(item, key, value)
            # Only counted once the row was saved without problems.
            summary["added" if is_new else "updated"] += 1
        except subprocess.TimeoutExpired:
            summary["skipped"] += 1
            summary["errors"].append(
                {"file": relative_path, "error": f"ffprobe took longer than {FFPROBE_TIMEOUT_SECONDS} seconds"}
            )
        except Exception as error:  # one bad file must never stop the whole scan
            summary["skipped"] += 1
            summary["errors"].append({"file": relative_path, "error": safe_text(str(error))})

    if unreadable_folders:
        # Some folders couldn't be read, so their videos may be missing from
        # the list. Removing them from the catalog now could be a mistake.
        summary["errors"].append(
            {
                "file": str(media_root),
                "error": "Some folders couldn't be opened, so nothing was removed from the catalog this time.",
            }
        )
    else:
        remove_missing_files(db, files, media_root, summary)

    db.commit()
    return summary


def remove_missing_files(db: Session, files: list[Path], media_root: Path, summary: dict) -> None:
    """Take videos that are no longer in the media folder out of the catalog.

    This only removes catalog entries; your actual files are never touched.
    Files that are still there but couldn't be read (skipped) are kept.

    Safety rule: if the scan found no videos at all, the catalog is left
    alone. An empty folder usually means a drive isn't plugged in or mounted,
    not that you deleted everything, and wiping the catalog then would lose
    its information (and, later, your watch progress).
    """
    still_there = {str(path.relative_to(media_root)) for path in files}
    gone = [item for item in db.scalars(select(MediaItem)) if item.file_path not in still_there]
    if not gone:
        return

    if not files:
        summary["errors"].append(
            {
                "file": str(media_root),
                "error": (
                    f"No videos found, so the {len(gone)} catalog entries were kept. "
                    "If your media is on a drive, check that it's connected."
                ),
            }
        )
        return

    for item in gone:
        db.delete(item)
    summary["removed"] = len(gone)
