"""The media scanner ("indexer").

It runs by itself (see library.py): when files in the media folder change,
and on a timer as a fallback. Nobody needs to press anything.

How the pieces fit together:
1. The scanner walks through the media folder (MEDIA_DIR, "/media" in the
   container) looking for video files.
2. For each new or changed file it runs ffprobe, a tool that comes with
   FFmpeg. ffprobe opens the file and reports what's inside: how long it is,
   its picture size, how its video and sound are encoded ("codecs"), its
   chapters, and its subtitle and audio tracks. Files whose size and
   last-changed time haven't changed since last time are skipped, so the
   regular re-checks cost almost nothing.
   The file name and folders say whether it's a movie or a TV episode
   (naming.py). Subtitle files next to a video ("Movie.en.srt") are found too.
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
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import MediaItem
from app.naming import parse_path

MEDIA_DIR = os.environ.get("MEDIA_DIR", "/media")

# File types treated as videos. Anything else is ignored.
VIDEO_EXTENSIONS = {".mp4", ".mkv", ".avi", ".mov", ".m4v", ".webm"}
# Subtitle files that can sit next to a video ("Movie.srt", "Movie.en.vtt").
SUBTITLE_EXTENSIONS = {".srt", ".vtt"}
# Subtitle formats that are text, so they can be turned into WebVTT for the
# browser. Picture-based ones (Blu-ray PGS, DVD) can't.
TEXT_SUBTITLE_CODECS = {"subrip", "srt", "ass", "ssa", "mov_text", "webvtt", "text"}

# Longest time ffprobe may spend on one file. A damaged file can make it hang;
# after this many seconds we give up on that file and move on.
FFPROBE_TIMEOUT_SECONDS = 15

# How long a video whose file has gone stays in the catalog (hidden, with
# everyone's progress) before it's deleted (see remove_missing_files).
MISSING_KEEP_DAYS = 30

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
    media folder, and no step may follow a symlink (shortcut). If someone
    swaps a folder or the file for a shortcut after the scan listed it, the
    open fails instead of reaching a file outside the media folder. The
    handle always refers to the exact file that was checked, so the size
    check and ffprobe can't be redirected by renaming things in between.
    (From an Aikido security review; carried over to the automatic scanner.)

    The caller must close the returned handle. Raises OSError on failure.
    """
    parts = Path(relative_path).parts
    if not parts:
        raise OSError("empty file path")
    current = root_fd
    try:
        for part in parts[:-1]:
            next_fd = os.open(part, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW, dir_fd=current)
            if current != root_fd:
                os.close(current)
            current = next_fd
        # O_NONBLOCK stops a swapped-in named pipe from hanging the scan.
        file_fd = os.open(parts[-1], os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=current)
    finally:
        if current != root_fd:
            os.close(current)
    if not stat.S_ISREG(os.fstat(file_fd).st_mode):
        os.close(file_fd)
        raise OSError("not a regular file")
    return file_fd


def run_ffprobe(path: Path, fd: int | None = None) -> dict:
    """Ask ffprobe what's inside a file. Returns its answer as a dictionary.

    When `fd` (an already-open file handle, see open_inside_root) is given,
    ffprobe reads that exact open file instead of looking the name up again.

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
            "-protocol_whitelist",
            "file",
            "-v",
            "quiet",
            "-print_format",
            "json",
            # Ask only for the facts we store (see parse_probe), so a file
            # stuffed with huge tags or descriptions can't produce a huge answer.
            "-show_entries",
            (
                "format=format_name,duration"
                ":stream=codec_type,codec_name,width,height,duration,channels"
                ":stream_tags=language,title"
                ":stream_disposition=attached_pic,default"
                ":chapter=start_time,end_time:chapter_tags=title"
            ),
            target,
        ],
        # Let ffprobe use the already-open file handle (and only that one).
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
    output = b""
    too_big = False
    try:
        if process.stdout is None:
            raise ValueError("ffprobe produced no output")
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
        if process.stdout is not None:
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
        (s for s in streams if s.get("codec_type") == "video" and not (s.get("disposition") or {}).get("attached_pic")),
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
        "chapters": _chapters(probe.get("chapters") or []),
        "audio_tracks": _tracks(streams, "audio"),
        "embedded_subtitles": _tracks(streams, "subtitle"),
    }


def _tags(stream: dict) -> dict:
    return {str(k).lower(): v for k, v in (stream.get("tags") or {}).items()}


def _tracks(streams: list, kind: str) -> list[dict]:
    """The audio or subtitle tracks, numbered in order (the 2nd audio track is 1).

    That number is what FFmpeg calls "a:1" / "s:1", used to pick a track.
    """
    found = []
    for stream in (s for s in streams if s.get("codec_type") == kind):
        tags = _tags(stream)
        codec = stream.get("codec_name") or None
        track = {
            "index": len(found),
            # "und" = undetermined: treat it as unknown.
            "language": tags.get("language") if tags.get("language") not in (None, "", "und") else None,
            "title": (tags.get("title") or None),
            "codec": codec,
            "default": bool((stream.get("disposition") or {}).get("default")),
        }
        if kind == "audio":
            track["channels"] = _to_int(stream.get("channels"))
        else:
            track["supported"] = codec in TEXT_SUBTITLE_CODECS
        found.append(track)
    return found


def _chapters(chapters: list) -> list[dict]:
    result = []
    for chapter in chapters:
        start, end = _to_float(chapter.get("start_time")), _to_float(chapter.get("end_time"))
        if start is None:
            continue
        title = (_tags(chapter).get("title") or "").strip() or f"Chapter {len(result) + 1}"
        result.append({"title": title[:200], "start": start, "end": end})
    return result


def sidecar_subtitles(video: Path) -> list[dict]:
    """Subtitle files next to a video: "Movie.srt", "Movie.en.srt", "Movie.English.forced.vtt".

    Returned with their path inside the media folder, so the subtitle
    endpoint can serve them (after checking the path again).
    """
    found = []
    try:
        siblings = sorted(video.parent.iterdir())
    except OSError:
        return found
    stem = video.stem
    for path in siblings:
        if path.suffix.lower() not in SUBTITLE_EXTENSIONS or not path.name.startswith(stem):
            continue
        middle = path.name[len(stem) : -len(path.suffix)]
        if middle and not middle.startswith("."):
            continue  # "Movie 2.srt" belongs to another video
        labels = [part for part in middle.split(".") if part]
        found.append(
            {
                "file": path.name,
                "language": labels[0] if labels else None,
                "title": " ".join(labels) or None,
                "codec": path.suffix.lower().lstrip("."),
                "supported": True,
            }
        )
    return found


def subtitle_list(embedded: list[dict], sidecars: list[dict]) -> list[dict]:
    """One list of subtitles: "e<n>" = inside the file, "x<n>" = a file next to it."""
    return [{**track, "id": f"e{track['index']}", "kind": "embedded"} for track in embedded] + [
        {**track, "id": f"x{n}", "kind": "external", "index": n} for n, track in enumerate(sidecars)
    ]


def title_from_filename(path: Path) -> str:
    """Make a readable title from a file name: "My.Movie_2020.mkv" -> "My Movie 2020"."""
    title = path.stem.replace(".", " ").replace("_", " ")
    return " ".join(title.split()) or path.name


def _identity(media_type: str, title: str | None, show: str | None, season, episode, year) -> tuple | None:
    """What a video *is*, independent of its file name: a show's episode, or a film and its year.

    None when the name doesn't say enough to be sure (a film without a year,
    an episode without a show, season and number).
    """
    if media_type == "episode":
        if show and season is not None and episode is not None:
            return ("episode", " ".join(show.lower().split()), season, episode)
        return None
    if title and year is not None:
        return ("movie", " ".join(title.lower().split()), year)
    return None


def adopt_renamed_files(files: list[Path], media_root: Path, known: dict[str, MediaItem], summary: dict) -> None:
    """Move catalog entries over to files that replaced them under a new name.

    Sonarr and Radarr rename a file when they upgrade it (".. Bluray-1080p.mkv"
    becomes ".. WEBDL-2160p.mkv"), and people reorganise folders. Without
    this, the old entry would go missing and the new file would get a fresh
    entry, so everyone's progress, "watched" marks, hidden marks and watch
    parties would stay behind on the old one.

    A new file takes over an entry (keeping its id, and so all of that) when
    both say they're the same video: same show, season and episode, or same
    film title and year (see _identity). Only one-to-one matches count: if two
    files or two entries share an identity (say two versions of one film),
    nothing is moved, because guessing could give progress to the wrong file.
    Entries already marked missing can be taken over too. The scan then
    updates the entry from the new file as usual.
    """
    present = {str(path.relative_to(media_root)) for path in files}
    gone: dict[tuple, list[MediaItem]] = {}
    for file_path, item in known.items():
        if file_path in present:
            continue
        key = _identity(
            item.media_type, item.title, item.show_title, item.season_number, item.episode_number, item.year
        )
        if key is not None:
            gone.setdefault(key, []).append(item)
    if not gone:
        return
    arrived: dict[tuple, list[str]] = {}
    for relative_path in present - known.keys():
        name = parse_path(relative_path)
        key = _identity(
            name.media_type, name.title, name.show_title, name.season_number, name.episode_number, name.year
        )
        if key is not None:
            arrived.setdefault(key, []).append(relative_path)
    for key, items in gone.items():
        new_paths = arrived.get(key, [])
        if len(items) != 1 or len(new_paths) != 1:
            continue
        item, new_path = items[0], new_paths[0]
        del known[item.file_path]
        item.file_path = new_path
        known[new_path] = item
        summary["renamed"] += 1


# Saved changes are committed every this many added or updated files, so a
# first scan of a big library shows videos as it goes and a restart halfway
# keeps the work done so far. A scan with no changes commits nothing extra.
COMMIT_EVERY_FILES = 50


def scan_media(db: Session, on_commit: Callable[[], None] | None = None) -> dict:
    """Scan the media folder and update the catalog. Returns a summary.

    on_commit (optional) is called after each in-between commit (every
    COMMIT_EVERY_FILES changed files), so the page can be told new videos
    are there before the whole scan ends.

    Each file is handled on its own: if one is damaged, it's listed under
    "errors" and counted as "skipped", and the scan carries on with the rest.
    "unchanged" counts files skipped because they're the same as last time;
    "renamed" counts entries moved to a renamed or replaced file (see
    adopt_renamed_files); "missing" counts entries whose file just went
    missing (hidden, kept); "removed" counts entries deleted after being
    missing for MISSING_KEEP_DAYS.
    """
    media_root = Path(MEDIA_DIR).resolve()
    summary = {
        "files_found": 0,
        "added": 0,
        "updated": 0,
        "unchanged": 0,
        "skipped": 0,
        "removed": 0,
        "renamed": 0,
        "missing": 0,
        "errors": [],
    }

    if not media_root.is_dir():
        summary["errors"].append({"file": str(media_root), "error": "media folder not found"})
        return summary

    files, unreadable_folders = find_video_files(media_root)
    summary["files_found"] = len(files)
    for folder in unreadable_folders:
        summary["errors"].append({"file": folder, "error": "couldn't open this folder"})

    known = {item.file_path: item for item in db.scalars(select(MediaItem))}
    adopt_renamed_files(files, media_root, known, summary)
    # Hold the media folder open for the whole scan; every file is opened
    # relative to it without following shortcuts (see open_inside_root).
    try:
        root_fd = os.open(media_root, os.O_RDONLY | os.O_DIRECTORY)
    except OSError:
        summary["errors"].append({"file": str(media_root), "error": "couldn't open the media folder"})
        return summary
    try:
        _scan_files(db, files, media_root, root_fd, known, summary, on_commit)
    finally:
        os.close(root_fd)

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


def _scan_files(
    db: Session,
    files: list[Path],
    media_root: Path,
    root_fd: int,
    known: dict[str, MediaItem],
    summary: dict,
    on_commit: Callable[[], None] | None = None,
) -> None:
    """Add or update each file's catalog entry (one bad file never stops the rest).

    Commits every COMMIT_EVERY_FILES changed files. Entries moved by
    adopt_renamed_files go in with the first commit; that's safe, because
    each was moved to a file that exists. Missing files are only handled
    after the whole list (remove_missing_files), so a half-finished scan
    never hides anything.
    """
    committed_at = 0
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
            _scan_one(db, path, relative_path, root_fd, known.get(relative_path), summary)
        except subprocess.TimeoutExpired:
            summary["skipped"] += 1
            summary["errors"].append(
                {"file": relative_path, "error": f"ffprobe took longer than {FFPROBE_TIMEOUT_SECONDS} seconds"}
            )
        except Exception as error:  # one bad file must never stop the whole scan
            summary["skipped"] += 1
            summary["errors"].append({"file": relative_path, "error": safe_text(str(error))})
        changed = summary["added"] + summary["updated"]
        # Not while entries were moved to renamed files (adopt_renamed_files):
        # a moved entry must not be saved before its new file has been
        # scanned, or a scan cut short could leave it pointing at the new
        # file with the old file's details. Renames are few; first scans of
        # a big library (where batches matter) have none.
        if not summary["renamed"] and changed - committed_at >= COMMIT_EVERY_FILES:
            db.commit()
            committed_at = changed
            if on_commit is not None:
                on_commit()


def _scan_one(db: Session, path: Path, relative_path: str, root_fd: int, item: MediaItem | None, summary: dict) -> None:
    """Add or update one file's catalog entry (ffprobe only if it's new or changed).

    The file is opened once, without following shortcuts, and that same open
    file is used for the size check and for ffprobe (see open_inside_root).
    """
    file_fd = open_inside_root(root_fd, relative_path)
    try:
        _scan_open_file(db, path, relative_path, file_fd, item, summary)
    finally:
        os.close(file_fd)


def _scan_open_file(
    db: Session, path: Path, relative_path: str, file_fd: int, item: MediaItem | None, summary: dict
) -> None:
    info = os.fstat(file_fd)
    now = datetime.now(UTC)
    name = parse_path(relative_path)
    names = {
        "title": name.title,
        "media_type": name.media_type,
        "show_title": name.show_title,
        "season_number": name.season_number,
        "episode_number": name.episode_number,
    }
    # The year from the file name, if it has one. Without one, a year already
    # stored (from TMDB) is kept instead of being erased (found by a Greptile review).
    if name.year is not None or item is None:
        names["year"] = name.year
    sidecars = sidecar_subtitles(path)
    unchanged = (
        item is not None
        and item.file_size_bytes == info.st_size
        and item.file_mtime == info.st_mtime
        and item.audio_tracks is not None  # read by this version of the scanner
    )
    if unchanged:
        # Only the cheap parts can have changed: the name rules, and subtitle
        # files next to it. Embedded subtitles stay as they were. If nothing
        # differs, the database isn't touched at all, so re-checking a big
        # library every few minutes costs almost nothing.
        embedded = [t for t in item.subtitle_tracks or [] if t.get("kind") == "embedded"]
        embedded = [{k: v for k, v in t.items() if k not in ("id", "kind")} for t in embedded]
        # missing_since: a file that came back (drive plugged in again) is shown again.
        values = {**names, "subtitle_tracks": subtitle_list(embedded, sidecars), "missing_since": None}
        if all(getattr(item, key) == value for key, value in values.items()):
            summary["unchanged"] += 1
            return
    # A "savepoint" lets us undo just this one file's changes if saving it
    # fails, without losing the files saved before it.
    with db.begin_nested():
        if unchanged:
            values["last_scanned_at"] = now
        else:
            facts = parse_probe(run_ffprobe(path, file_fd))
            embedded = facts.pop("embedded_subtitles")
            values = {
                **names,
                **facts,
                "subtitle_tracks": subtitle_list(embedded, sidecars),
                "file_size_bytes": info.st_size,
                "file_mtime": info.st_mtime,
                "last_scanned_at": now,
                "missing_since": None,
            }
        if item is None:
            db.add(MediaItem(file_path=relative_path, added_at=now, **values))
        else:
            for key, value in values.items():
                setattr(item, key, value)
    # Only counted once the row was saved without problems.
    # A saved change counts as "updated" even if only the name or subtitle
    # files changed, so the page reloads and shows it (found by a Greptile review).
    summary["added" if item is None else "updated"] += 1


def remove_missing_files(db: Session, files: list[Path], media_root: Path, summary: dict) -> None:
    """Hide videos that are no longer in the media folder, and delete them after MISSING_KEEP_DAYS.

    This only changes catalog entries; your actual files are never touched.
    Files that are still there but couldn't be read (skipped) are kept.

    A missing video is first only marked (missing_since) and hidden from the
    library, search and requests. If the file comes back (a second drive
    plugged in again, a file being re-copied), it reappears with everyone's
    progress. Deleting an entry also deletes its progress, hidden marks and
    watch parties (ON DELETE CASCADE), so that only happens once it has been
    missing for MISSING_KEEP_DAYS. A file renamed or replaced under a new name
    keeps its entry instead (adopt_renamed_files, earlier in the scan).

    Safety rule: if the scan found no videos at all, the catalog is left
    alone. An empty folder usually means a drive isn't plugged in or mounted,
    not that you deleted everything, and hiding the whole library then would
    only be confusing.
    """
    db.flush()  # entries moved to renamed files (adopt_renamed_files) must be seen with their new path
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

    now = datetime.now(UTC)
    for item in gone:
        if item.missing_since is None:
            item.missing_since = now
            summary["missing"] += 1
        elif now - item.missing_since > timedelta(days=MISSING_KEEP_DAYS):
            db.delete(item)
            summary["removed"] += 1
