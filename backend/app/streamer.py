"""The media streamer: sends videos from the catalog to the web player.

There are two ways to play a video:

1. Direct stream. The file is sent exactly as it is. Browsers don't download
   a whole movie before playing; they ask for one piece at a time using an
   HTTP "Range" request ("send me bytes 1,000,000 to 2,000,000"). The server
   answers with status 206 "Partial Content" and just that piece. This is
   what makes the progress bar work: jumping to the middle of a movie only
   asks for the bytes from the middle onward. It's fast and costs no CPU,
   but only works when the browser understands the file's format.

2. HLS ("HTTP Live Streaming"). FFmpeg converts the video into a format
   every browser can play (H.264 video, AAC sound) and cuts it into short
   pieces called segments (about 4 seconds each, named seg_000.ts,
   seg_001.ts, ...). A small playlist file, index.m3u8, lists the segments
   in order, and the player fetches them one after another. Converting
   takes time and CPU, so the result is kept in the transcode cache
   (TRANSCODE_CACHE_DIR) and reused next time.

Path safety: every file path is checked with Path.resolve(), which follows
any shortcuts and ".." parts to the real location, and refused unless it's
inside the media folder or the cache folder. So no request can ever read
other files on the server.
"""

import contextlib
import json
import logging
import os
import re
import shutil
import subprocess
import threading
import time
import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path

# anyio comes with FastAPI/Starlette (no separate install). It reads files
# without blocking the server, and can be stopped cleanly mid-transfer.
import anyio
from sqlalchemy.orm import Session

from app.models import MediaItem

logger = logging.getLogger("uvicorn.error")

MEDIA_DIR = os.environ.get("MEDIA_DIR", "/media")
# Where converted HLS files are kept. In Docker this is its own storage area
# (the transcode_cache volume in docker-compose.yml).
TRANSCODE_CACHE_DIR = os.environ.get("TRANSCODE_CACHE_DIR", "/tmp/transcode-cache")  # noqa: S108
# Which graphics hardware FFmpeg may use for converting:
#   "none"  - the computer's processor only. Default, and the only option on
#             a Mac, because Docker containers there can't reach the GPU.
#   "vaapi" - Intel/AMD graphics on a Linux server (needs /dev/dri passed in).
#   "nvenc" - NVIDIA graphics on a Linux server (needs the NVIDIA runtime).
TRANSCODE_HW_ACCEL = os.environ.get("TRANSCODE_HW_ACCEL", "none")
VAAPI_DEVICE = os.environ.get("VAAPI_DEVICE", "/dev/dri/renderD128")

# Files are sent in 128 KB pieces, so even a 50 GB movie never has to fit in
# memory.
CHUNK_SIZE = 128 * 1024

# Longest time one HLS conversion may run before it's stopped (2 hours).
HLS_TIMEOUT_SECONDS = 2 * 60 * 60

# Each HLS segment is about this many seconds long.
HLS_SEGMENT_SECONDS = 4

# The only file names an HLS request may ask for: the playlist, or a segment
# like seg_000.ts (long videos go past seg_999.ts, so 3 to 6 digits).
# re.ASCII means "digits" are only 0-9, not digits from other alphabets.
HLS_FILE_NAME = re.compile(r"^(index\.m3u8|seg_\d{3,6}\.ts)$", re.ASCII)

# At most this many videos are converted at the same time. Converting is
# heavy work; without a limit, clicking HLS on many videos would start many
# conversions at once and slow everything down.
MAX_PARALLEL_CONVERSIONS = 2
_conversion_slots = threading.BoundedSemaphore(MAX_PARALLEL_CONVERSIONS)

# What kind of file each extension is, so the browser knows how to play it.
MEDIA_TYPES = {
    ".mp4": "video/mp4",
    ".m4v": "video/mp4",
    ".mov": "video/quicktime",
    ".mkv": "video/x-matroska",
    ".webm": "video/webm",
    ".avi": "video/x-msvideo",
}


class StreamError(Exception):
    """A problem to report to the web page, with the HTTP status to use."""

    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


# ---------------------------------------------------------------------------
# Path safety
# ---------------------------------------------------------------------------


def resolve_inside(base: Path, *parts: str) -> Path:
    """Join a path onto a base folder and make sure it stays inside it.

    resolve() turns the path into its real, final location (following ".."
    and shortcuts). If that location isn't inside the base folder, the
    request is refused.
    """
    base = base.resolve()
    path = base.joinpath(*parts).resolve()
    if not path.is_relative_to(base):
        raise StreamError(403, "That path is outside the allowed folder.")
    return path


def media_root() -> Path:
    return Path(MEDIA_DIR).resolve()


def cache_root() -> Path:
    return Path(TRANSCODE_CACHE_DIR).resolve()


def get_media_file(db: Session, media_id: int) -> tuple[MediaItem, Path]:
    """Find a catalog entry and the real file on disk it points to."""
    item = db.get(MediaItem, media_id)
    if item is None:
        raise StreamError(404, f"No video with id {media_id} in the catalog.")
    path = resolve_inside(media_root(), item.file_path)
    if not path.is_file():
        raise StreamError(404, "The video file is missing. Is the drive connected? The library checks again on its own.")
    return item, path


def media_type_for(path: Path) -> str:
    return MEDIA_TYPES.get(path.suffix.lower(), "application/octet-stream")


# ---------------------------------------------------------------------------
# Direct streaming with byte ranges (HTTP 206)
# ---------------------------------------------------------------------------


@dataclass
class ByteRange:
    """A piece of a file, from byte "start" to byte "end" (both included)."""

    start: int
    end: int

    @property
    def length(self) -> int:
        return self.end - self.start + 1


class RangeNotSatisfiable(Exception):
    """The browser asked for a piece of the file that doesn't exist (HTTP 416)."""


RANGE_HEADER = re.compile(r"^bytes=(\d*)-(\d*)$", re.ASCII)

# Bigger than any real file (a billion gigabytes).
_HUGE = 10**18


def _byte_number(digits: str) -> int:
    """Turn the digits of a byte position into a number, safely.

    Python refuses to convert numbers longer than 4,300 digits (a safety
    limit), which made a silly header like "bytes=000…(5,000 digits)" crash
    the request (found by a Greptile review). Numbers that long are far
    beyond any file anyway, so they're treated as "bigger than the file".
    """
    digits = digits.lstrip("0") or "0"
    return _HUGE if len(digits) > 18 else int(digits)


def parse_range(header: str | None, file_size: int) -> ByteRange | None:
    """Work out which bytes the browser asked for.

    Returns None when the whole file should be sent (status 200), a
    ByteRange for a valid request (206), or raises RangeNotSatisfiable (416)
    when the request is malformed or asks for bytes past the end of the file.

    Forms understood (one range per request):
      bytes=500-999   bytes 500 to 999
      bytes=500-      byte 500 to the end of the file
      bytes=-500      the last 500 bytes

    Why some requests are ignored instead of refused (RFC 9110 §14.2, the
    HTTP standard; context for future changes):
    - A unit other than "bytes" (e.g. "items=0-5") MUST be ignored, so the
      whole file is sent. Refusing it with 416 would break the standard.
    - Several ranges at once ("bytes=0-99,200-299") need a special
      multi-part reply that video players never ask for. The standard lets a
      server ignore them, so the whole file is sent.
    - An empty file has no bytes to pick from; the standard lets a server
      ignore the range, so the (empty) whole file is sent.
    - A malformed "bytes=" value (e.g. "bytes=abc") is refused with 416.
      The standard allows either ignoring or refusing; 416 was chosen in the
      Slice 1 spec so mistakes are visible.
    """
    if header is None:
        return None
    header = header.strip()
    if not header.lower().startswith("bytes="):
        return None  # unknown unit: ignore (RFC 9110 §14.2 "MUST ignore")
    if "," in header or file_size == 0:
        return None  # several ranges, or an empty file: ignore, send it all
    match = RANGE_HEADER.match("bytes=" + header[len("bytes=") :])
    if not match:
        raise RangeNotSatisfiable
    start_text, end_text = match.groups()

    if start_text == "":
        # "bytes=-500": the last 500 bytes of the file.
        if end_text == "" or _byte_number(end_text) == 0:
            raise RangeNotSatisfiable
        start = max(0, file_size - _byte_number(end_text))
        end = file_size - 1
    else:
        start = _byte_number(start_text)
        # A missing end, or one past the end of the file, means "to the end".
        end = file_size - 1 if end_text == "" else min(_byte_number(end_text), file_size - 1)

    if not 0 <= start <= end < file_size:
        raise RangeNotSatisfiable
    return ByteRange(start, end)


async def iter_file(path: Path, start: int, length: int) -> AsyncIterator[bytes]:
    """Read part of a file in small chunks, one at a time.

    If the viewer closes the tab or jumps elsewhere in the video, the
    connection drops mid-send. That's normal and happens on every seek: the
    server stops this function, and the "finally" block closes the file.

    Why this is "async" (context for future changes; don't turn it back
    into a plain "def"): Starlette (the web framework under FastAPI) can
    only stop an async generator when a viewer disconnects. A plain
    generator is left paused with its file still open, possibly forever
    (Starlette discussion #3333). That was measured here: 5 interrupted
    downloads left 5 files open. With this version they're closed at once.
    """
    remaining = length
    file = await anyio.open_file(path, "rb")
    try:
        await file.seek(start)
        while remaining > 0:
            chunk = await file.read(min(CHUNK_SIZE, remaining))
            if not chunk:
                break  # the file got shorter while we were sending it
            remaining -= len(chunk)
            yield chunk
    finally:
        # "shield" lets the file close properly even though the transfer is
        # being cancelled (the same approach Starlette's own FileResponse uses).
        with anyio.CancelScope(shield=True):
            await file.aclose()


# ---------------------------------------------------------------------------
# HLS conversion with FFmpeg
# ---------------------------------------------------------------------------

# One lock per video, so two people pressing "play with HLS" on the same
# video don't start two conversions that write to the same folder.
_hls_locks: dict[int, threading.Lock] = {}
_hls_locks_guard = threading.Lock()


def _lock_for(media_id: int) -> threading.Lock:
    with _hls_locks_guard:
        return _hls_locks.setdefault(media_id, threading.Lock())


def hls_dir(media_id: int) -> Path:
    """The cache folder for one video's HLS files: <cache>/<media_id>/."""
    return resolve_inside(cache_root(), str(media_id))


def _source_fingerprint(source: Path) -> dict:
    """Size and modified-time of the source file, to spot when it changes."""
    stat = source.stat()
    return {"size": stat.st_size, "mtime": stat.st_mtime}


@dataclass(frozen=True)
class Profile:
    """Which version of a video to convert: an audio track and a maximum picture height.

    The default (first audio track, original size) uses current.json, as
    before; other choices get their own record, e.g. current-a1-720.json, and
    their own cached conversion.
    """

    audio: int = 0
    height: int | None = None  # None = original size

    @property
    def name(self) -> str:
        return "default" if self == Profile() else f"a{self.audio}-{self.height or 'src'}"

    @property
    def record(self) -> str:
        return "current.json" if self == Profile() else f"current-{self.name}.json"


# Picture heights people can choose, with the most data per second each may
# use (for slow connections: 720 is fine on most mobile data, 480 on poor Wi-Fi).
QUALITY_HEIGHTS = {1080: "8M", 720: "3M", 480: "1500k"}
_RECORD_NAME = re.compile(r"^current(-a\d{1,2}-(?:src|\d{3,4}))?\.json$", re.ASCII)

# Set when a hardware conversion failed (e.g. the graphics card isn't visible
# to the container): conversions then use the processor until the backend
# restarts, instead of failing every time.
_hardware_failed = False


def effective_hw_accel() -> str:
    """The hardware actually used for converting ("none" after a hardware failure)."""
    return "none" if _hardware_failed else TRANSCODE_HW_ACCEL


def _scale(height: int | None, tail: str = "") -> str:
    """The resize filter: even dimensions (H.264 needs them), at most `height` tall."""
    if height is None:
        return "scale=trunc(iw/2)*2:trunc(ih/2)*2" + tail
    return f"scale=-2:trunc(min(ih\\,{height})/2)*2" + tail


def _video_options(accel: str, height: int | None = None) -> tuple[list[str], list[str]]:
    """FFmpeg options for the chosen hardware: (before the input, for the output).

    Every option makes sure the picture size is an even number of pixels,
    which H.264 requires. A chosen quality also caps the data rate.
    """
    limit = ["-maxrate", QUALITY_HEIGHTS[height], "-bufsize", QUALITY_HEIGHTS[height]] if height else []
    if accel == "none":
        # Software encoding with the libx264 encoder. "veryfast" keeps the
        # conversion quick; crf 23 is a good balance of size and quality.
        # "-sc_threshold 0" stops libx264 adding extra keyframes at scene
        # changes; with it, the forced keyframes every 4 s (see
        # _ffmpeg_command) are the only ones, so segments come out an even
        # 4 s. Standard HLS practice; it also keeps segments aligned if more
        # quality levels are added later.
        return [], [
            "-vf",
            _scale(height),
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            *limit,
            "-sc_threshold",
            "0",
            "-pix_fmt",
            "yuv420p",
        ]
    if accel == "vaapi":
        # Intel/AMD graphics on Linux. The video is decoded by the processor,
        # then uploaded to the graphics chip for encoding.
        return ["-vaapi_device", VAAPI_DEVICE], [
            "-vf",
            _scale(height, ",format=nv12,hwupload"),
            "-c:v",
            "h264_vaapi",
            "-qp",
            "23",
            *limit,
        ]
    if accel == "nvenc":
        # NVIDIA graphics on Linux: decoded by the processor, encoded by the GPU.
        return [], [
            "-vf",
            _scale(height),
            "-c:v",
            "h264_nvenc",
            "-preset",
            "p4",
            "-cq",
            "23",
            *limit,
            "-pix_fmt",
            "yuv420p",
        ]
    raise StreamError(500, f'TRANSCODE_HW_ACCEL is "{TRANSCODE_HW_ACCEL}"; it must be "none", "vaapi" or "nvenc".')


def _ffmpeg_command(
    source: Path, out_dir: Path, profile: Profile = Profile(), accel: str | None = None, *, copy_video: bool = False
) -> list[str]:
    """Build the FFmpeg command as a list of separate words.

    Passing a list (not one long text line through a shell) means a strange
    file name can never be misread as an extra command.

    When the picture is already H.264, it is copied and only the sound is
    converted. Blu-ray sound (DTS, Dolby) is silent in a browser; stereo AAC
    is not. Copying the picture makes that ready in seconds instead of
    re-encoding the whole video.
    """
    input_options, video_options = ([], []) if copy_video else _video_options(accel or effective_hw_accel(), profile.height)
    picture = ["-c:v", "copy"] if copy_video else [
        *video_options,
        # Start a new keyframe every 4 seconds so segments split cleanly.
        "-force_key_frames",
        f"expr:gte(t,n_forced*{HLS_SEGMENT_SECONDS})",
    ]
    return [
        "ffmpeg",
        "-nostdin",
        "-hide_banner",
        "-loglevel",
        "error",
        "-y",
        *input_options,
        # Only read local files (see the same option in indexer.run_ffprobe).
        "-protocol_whitelist",
        "file",
        "-i",
        str(source),
        # Use the first video track and, if there is one, the first audio track.
        # Capital "V" means "video, but not cover art": with a small "v", a
        # file whose cover picture comes first would convert the picture
        # instead of the movie (found by a Greptile review). This matches the
        # scanner, which also skips cover art.
        "-map",
        "0:V:0",
        "-map",
        f"0:a:{profile.audio}?",
        *picture,
        # Stereo AAC sound, which every browser plays.
        "-c:a",
        "aac",
        "-b:a",
        "160k",
        "-ac",
        "2",
        # Leave out subtitles for now.
        "-sn",
        "-f",
        "hls",
        "-hls_time",
        str(HLS_SEGMENT_SECONDS),
        "-hls_playlist_type",
        "vod",
        "-hls_segment_filename",
        str(out_dir / "seg_%03d.ts"),
        str(out_dir / "index.m3u8"),
    ]


# ---------------------------------------------------------------------------
# HLS conversion versions
#
# Each finished conversion of a video gets its own folder (a "version") and
# its own web addresses:
#
#   <cache>/<media_id>/current.json          which version is current, and
#                                            which source file it came from
#   <cache>/<media_id>/<version>/index.m3u8  the playlist
#   <cache>/<media_id>/<version>/seg_000.ts  the segments
#
# Why (context for future changes; found by a Greptile review): when a
# changed video was converted again, the old version's files used to be
# deleted and replaced under the same names. Anyone watching right then saw
# missing segments, or mixed segments from the old and new conversion. Now a
# new conversion goes into a new folder and only becomes "current" when it's
# complete; viewers of the old one keep its own addresses, and old versions
# are kept for KEEP_OLD_VERSIONS_SECONDS after being replaced before they're
# deleted.
# ---------------------------------------------------------------------------

# A version folder's name: 16 random hex characters.
HLS_VERSION_NAME = re.compile(r"^[0-9a-f]{16}$", re.ASCII)

# How long a replaced conversion is kept for people still watching it.
# Also: a video used this recently is never removed by the size limit.
KEEP_OLD_VERSIONS_SECONDS = 6 * 60 * 60

# Longest an already-converted video waits for its lock (held only briefly
# by tidying up or the cache size check) before answering 409.
CACHED_LOCK_WAIT_SECONDS = 5

# Largest the whole transcode cache may get, in gigabytes (set
# TRANSCODE_CACHE_MAX_GB to change it). See _enforce_cache_limit.


def _cache_max_bytes() -> int:
    """TRANSCODE_CACHE_MAX_GB in bytes; a typo falls back to 50 GB instead of stopping the backend."""
    value = os.environ.get("TRANSCODE_CACHE_MAX_GB", "").strip() or "50"
    try:
        gigabytes = float(value)
        if gigabytes > 0 and gigabytes != float("inf"):
            return int(gigabytes * 1e9)
    except ValueError:
        pass
    logger.warning("TRANSCODE_CACHE_MAX_GB=%r isn't a positive number; using 50", value)
    return int(50e9)


TRANSCODE_CACHE_MAX_BYTES = _cache_max_bytes()

# Files of the older single-folder layout (before versions existed).
_LEGACY_FILES = re.compile(r"^(index\.m3u8|seg_\d{3,6}\.ts|source\.json)$", re.ASCII)


def _read_current(video_dir: Path, profile: Profile = Profile()) -> dict | None:
    """Which version is current for a video, or None if there isn't one.

    A missing or damaged record, or one pointing at a missing playlist, just
    means "convert again".
    """
    try:
        record = json.loads((video_dir / profile.record).read_text())
        version = record["version"]
        if not isinstance(version, str) or not HLS_VERSION_NAME.fullmatch(version):
            return None
        if not resolve_inside(video_dir, version, "index.m3u8").is_file():
            return None
        return record
    except (OSError, ValueError, KeyError, TypeError, StreamError):
        return None


def _set_current(video_dir: Path, version: str, fingerprint: dict, profile: Profile = Profile()) -> None:
    """Make a finished version the current one, in a single step.

    The record is written to a temporary file and then renamed over the old
    one; a rename is all-or-nothing, so readers see either the old or the
    new record, never half of one.
    """
    temporary = video_dir / f"{profile.record}.tmp"
    temporary.write_text(json.dumps({"version": version, "source": fingerprint}))
    os.replace(temporary, video_dir / profile.record)


def _current_versions(video_dir: Path) -> set[str]:
    """Every version some choice (audio track / quality) currently points at."""
    versions = set()
    for record in video_dir.glob("current*.json"):
        if _RECORD_NAME.fullmatch(record.name):
            try:
                version = json.loads(record.read_text()).get("version")
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(version, str):
                versions.add(version)
    return versions


def _clean_up(video_dir: Path) -> None:
    """Delete what nobody needs any more (called while holding this video's lock).

    - Versions replaced more than KEEP_OLD_VERSIONS_SECONDS ago.
    - Unfinished conversion folders ("*.tmp") left by a crash or restart.
      With the lock held, none of them can belong to a running conversion.
    - Files of the older single-folder layout.
    """
    if not video_dir.is_dir():
        return
    current = _current_versions(video_dir)
    now = time.time()
    for child in video_dir.iterdir():
        name = child.name
        if child.is_dir() and name.endswith(".tmp"):
            shutil.rmtree(child, ignore_errors=True)
        elif child.is_dir() and HLS_VERSION_NAME.fullmatch(name) and name not in current:
            replaced_marker = child / "replaced"
            try:
                replaced_at = replaced_marker.stat().st_mtime
            except OSError:
                # Not marked as replaced (e.g. a crash just before marking):
                # mark it now, so it's kept for the full grace period.
                replaced_marker.touch()
                continue
            if now - replaced_at > KEEP_OLD_VERSIONS_SECONDS:
                shutil.rmtree(child, ignore_errors=True)
        elif child.is_file() and _LEGACY_FILES.fullmatch(name):
            child.unlink(missing_ok=True)


def _mark_used(video_dir: Path) -> None:
    """Note that this video's conversion was just asked for (for the size limit)."""
    # A failure here only affects which video the size limit removes first.
    with contextlib.suppress(OSError):
        (video_dir / "last_used").touch()


def _folder_size(folder: Path) -> int:
    total = 0
    for path in folder.rglob("*"):
        try:
            if path.is_file():
                total += path.stat().st_size
        except OSError:
            pass  # removed while we were counting
    return total


def _enforce_cache_limit(keep_media_id: int) -> None:
    """Keep the whole transcode cache under TRANSCODE_CACHE_MAX_GB.

    When it's over the limit, whole videos' conversions are removed, the
    least recently used first (they're simply converted again if someone
    asks for them later). Never removed: the video just converted, videos
    used within KEEP_OLD_VERSIONS_SECONDS (someone may be watching), and
    videos being converted right now. If only those remain, the cache may
    stay over the limit for a while; a warning is logged.

    Why (context for future changes; found by a Greptile review, and
    CLAUDE.md asks for bounded transcode caches): without a limit, converting
    a whole library would fill the host's disk with a second copy of it.
    """
    # Only one size check at a time: two conversions finishing together
    # could otherwise delete folders the other is still measuring, and a
    # successful conversion would report an error (found by a Greptile
    # review). If a check is already running, it covers this one too.
    if not _cache_limit_guard.acquire(blocking=False):
        return
    try:
        _remove_least_recently_used(keep_media_id)
    finally:
        _cache_limit_guard.release()


_cache_limit_guard = threading.Lock()


def _last_used(folder: Path) -> float | None:
    """When a video's conversion was last asked for (None if the folder is gone)."""
    try:
        return (folder / "last_used").stat().st_mtime
    except OSError:
        try:
            return folder.stat().st_mtime
        except OSError:
            return None


def _remove_least_recently_used(keep_media_id: int) -> None:
    root = cache_root()
    if not root.is_dir():
        return
    videos = []
    for child in root.iterdir():
        if child.name.isdigit() and child.is_dir():
            last_used = _last_used(child)
            if last_used is not None:
                videos.append((last_used, int(child.name), child, _folder_size(child)))
    total = sum(size for *_, size in videos)
    if total <= TRANSCODE_CACHE_MAX_BYTES:
        return

    for _listed_last_used, media_id, folder, size in sorted(videos):  # oldest first
        if total <= TRANSCODE_CACHE_MAX_BYTES:
            break
        if media_id == keep_media_id:
            continue
        lock = _lock_for(media_id)
        if not lock.acquire(blocking=False):
            continue  # being converted, or being handed to a viewer, right now
        try:
            # Check again *while holding the lock*: a viewer may have asked
            # for this video since the list was made. Cached requests mark a
            # video as used while holding the same lock (see prepare_hls), so
            # a video can't be handed to a viewer and deleted at the same
            # time (found by a Greptile review).
            last_used = _last_used(folder)
            if last_used is None or time.time() - last_used < KEEP_OLD_VERSIONS_SECONDS:
                continue  # gone already, or used recently (someone may be watching)
            shutil.rmtree(folder, ignore_errors=True)
            total -= size
            logger.info("Transcode cache over its limit: removed the conversion of video %d", media_id)
        finally:
            lock.release()

    if total > TRANSCODE_CACHE_MAX_BYTES:
        logger.warning(
            "Transcode cache is %.2f GB, over its %.2f GB limit, but everything left was used recently",
            total / 1e9,
            TRANSCODE_CACHE_MAX_BYTES / 1e9,
        )


def _hls_info(media_id: int, version: str, cached: bool, profile: Profile = Profile()) -> dict:
    version_dir = resolve_inside(hls_dir(media_id), version)
    return {
        "media_id": media_id,
        "ready": True,
        "cached": cached,
        "version": version,
        "playlist_url": f"/api/stream/{media_id}/hls/{version}/index.m3u8",
        "segment_count": len(list(version_dir.glob("seg_*.ts"))),
        "hw_accel": effective_hw_accel(),
        "audio_track": profile.audio,
        "max_height": profile.height,
    }


def prepare_hls(db: Session, media_id: int, profile: Profile = Profile()) -> dict:
    """Make sure HLS files exist for a video, converting it if needed.

    The conversion is written to a temporary folder first and only becomes
    the current version when FFmpeg finishes successfully, so a half-finished
    conversion is never served. If the source file has changed since the
    last conversion, it's converted again into a new version; the old one
    stays available for anyone still watching it (see "HLS conversion
    versions" above).
    """
    item, source = get_media_file(db, media_id)
    video_codec = item.video_codec
    if profile.audio and profile.audio >= len(item.audio_tracks or []):
        raise StreamError(422, "This video doesn't have that audio track.")
    if profile.height is not None and profile.height not in QUALITY_HEIGHTS:
        raise StreamError(422, f"Quality must be one of {sorted(QUALITY_HEIGHTS)} or original.")
    # Hand the database connection back now. A conversion can take many
    # minutes, and requests waiting for it would otherwise each keep a
    # connection from the shared pool; enough of them would block library
    # reads and progress saves (found by a Greptile review).
    db.close()
    video_dir = hls_dir(media_id)
    fingerprint = _source_fingerprint(source)
    lock = _lock_for(media_id)

    # Take this video's lock, but never wait for a conversion.
    #
    # Why (context for future changes; found by a Greptile review): waiting for
    # a conversion kept one of the server's ~40 worker threads busy for the
    # whole conversion (up to 2 hours). About 40 waiting requests froze the
    # entire backend: /health, the library and streaming stopped answering.
    # That was measured: with 45 requests waiting, /health gave no answer for
    # 10 s. So if someone is converting, the answer is 409 at once and the
    # player asks again in a few seconds.
    #
    # An already-converted video still takes the lock, briefly (only tidying
    # up or the cache size check can hold it then, for a moment). Marking it as
    # used while holding the lock means the cache size check can't delete it
    # while it's being handed to a viewer (also found by a Greptile review).
    # Reading current.json itself needs no lock (it's replaced in one step).
    current = _read_current(video_dir, profile)
    already_converted = bool(current and current.get("source") == fingerprint)
    got_lock = lock.acquire(timeout=CACHED_LOCK_WAIT_SECONDS) if already_converted else lock.acquire(blocking=False)
    if not got_lock:
        raise StreamError(409, "This video is already being converted. It'll be ready soon.")
    try:
        # Check again now that the lock is held (it may have been finished,
        # or removed by the cache size check, just now).
        _clean_up(video_dir)
        current = _read_current(video_dir, profile)
        if current and current.get("source") == fingerprint:
            _mark_used(video_dir)
            return _hls_info(media_id, current["version"], cached=True, profile=profile)

        if not _conversion_slots.acquire(blocking=False):
            raise StreamError(
                503,
                f"Already converting {MAX_PARALLEL_CONVERSIONS} videos. "
                "Try again when one finishes, or use Direct stream.",
            )
        try:
            version = _convert(source, video_dir, fingerprint, profile, video_codec)
        except PermissionError as error:
            # Happens if the cache volume was created by an older version that
            # ran as another user (the backend now runs as user 1000, "app").
            raise StreamError(
                500,
                "The transcode cache folder isn't writable. Run `docker compose down`, then "
                "`docker volume rm clean-homemedia_transcode_cache`, then start again.",
            ) from error
        finally:
            _conversion_slots.release()

        _mark_used(video_dir)
        _enforce_cache_limit(keep_media_id=media_id)
        return _hls_info(media_id, version, cached=False, profile=profile)
    finally:
        lock.release()


def _convert(
    source: Path, video_dir: Path, fingerprint: dict, profile: Profile = Profile(), video_codec: str | None = None
) -> str:
    """Convert into a new version folder and make it current. Returns the version name.

    FFmpeg writes into "<version>.tmp"; only a complete conversion is
    renamed to "<version>" and recorded as current. The version it replaces
    is marked "replaced" and kept for a while for anyone still watching it.
    """
    video_dir.mkdir(parents=True, exist_ok=True)
    version = uuid.uuid4().hex[:16]
    work_dir = resolve_inside(video_dir, f"{version}.tmp")
    work_dir.mkdir()
    try:
        try:
            # H.264 picture can be kept as-is. Only the sound has to change
            # for the browser. If copying the picture fails, re-encode it.
            copy_video = profile.height is None and (video_codec or "").lower() == "h264"
            result = _run_ffmpeg(_ffmpeg_command(source, work_dir, profile, copy_video=copy_video))
            if result.returncode != 0 and copy_video:
                logger.warning(
                    "Keeping the original picture failed, re-encoding it: %s",
                    result.stderr.strip()[-300:],
                )
                for leftover in work_dir.iterdir():
                    leftover.unlink(missing_ok=True)
                result = _run_ffmpeg(_ffmpeg_command(source, work_dir, profile))
            if result.returncode != 0 and effective_hw_accel() != "none":
                # The graphics card couldn't do it (not visible to the
                # container, driver missing...). Use the processor instead, now
                # and for later conversions, so playback still works.
                global _hardware_failed
                _hardware_failed = True
                logger.warning(
                    "Hardware conversion (%s) failed, using the processor instead: %s",
                    TRANSCODE_HW_ACCEL,
                    result.stderr.strip()[-300:],
                )
                for leftover in work_dir.iterdir():
                    leftover.unlink(missing_ok=True)
                result = _run_ffmpeg(_ffmpeg_command(source, work_dir, profile, accel="none"))
        except subprocess.TimeoutExpired as error:
            # subprocess.run has already stopped FFmpeg at this point.
            raise StreamError(
                504, f"Converting took longer than {HLS_TIMEOUT_SECONDS // 60} minutes and was stopped."
            ) from error
        if result.returncode != 0:
            # FFmpeg's explanation goes to the backend log only: it contains
            # internal paths the page has no need for (found by a Greptile review).
            logger.warning("FFmpeg failed (exit code %s): %s", result.returncode, result.stderr.strip()[-1000:])
            raise StreamError(500, "FFmpeg couldn't convert this video. Details are in the backend logs.")
        if not (work_dir / "index.m3u8").is_file():
            raise StreamError(500, "FFmpeg finished but made no playlist.")

        work_dir.rename(resolve_inside(video_dir, version))
        previous = (_read_current(video_dir, profile) or {}).get("version")
        _set_current(video_dir, version, fingerprint, profile)
        if previous:
            # Start the old version's grace period (see _clean_up).
            resolve_inside(video_dir, previous, "replaced").touch()
    finally:
        shutil.rmtree(work_dir, ignore_errors=True)  # no-op after a successful rename
    return version


def _run_ffmpeg(command: list[str]) -> subprocess.CompletedProcess:
    return subprocess.run(
        command,
        shell=False,
        capture_output=True,
        text=True,
        errors="replace",
        timeout=HLS_TIMEOUT_SECONDS,
        check=False,
    )


def current_version(media_id: int) -> str:
    """The current version of a video's HLS conversion (404 if there is none)."""
    record = _read_current(hls_dir(media_id))
    if record is None:
        raise StreamError(404, "HLS isn't prepared for this video yet. Prepare it first.")
    return record["version"]


def hls_file(media_id: int, file_name: str, version: str | None = None) -> Path:
    """Find one HLS file (playlist or segment) for a video, safely.

    The name must look exactly like "index.m3u8" or "seg_000.ts", and the
    version like 16 hex characters: no slashes, no "..", nothing else. The
    final path is also checked to be inside this video's cache folder.
    Without a version, the current one is used.
    """
    if not HLS_FILE_NAME.fullmatch(file_name):
        raise StreamError(404, "Not a valid HLS file name.")
    if version is None:
        version = current_version(media_id)
    elif not HLS_VERSION_NAME.fullmatch(version):
        raise StreamError(404, "Not a valid HLS version.")
    path = resolve_inside(hls_dir(media_id), version, file_name)
    if not path.is_file():
        raise StreamError(404, "This HLS file doesn't exist (the conversion may have been replaced and removed).")
    return path


# ---------------------------------------------------------------------------
# Subtitles for the browser (WebVTT)
# ---------------------------------------------------------------------------

# Track ids as the catalog lists them: "e0" = first subtitle track inside the
# file, "x0" = first subtitle file next to it.
SUBTITLE_ID = re.compile(r"^[ex]\d{1,3}$", re.ASCII)
SUBTITLE_TIMEOUT_SECONDS = 120


def subtitle_file(db: Session, media_id: int, track_id: str) -> Path:
    """A subtitle track as a WebVTT file (the format browsers read), converted once and cached.

    Embedded text subtitles are extracted with FFmpeg; subtitle files next to
    the video (.srt/.vtt) are converted the same way. Picture-based subtitles
    (Blu-ray/DVD) can't become text, so they're refused.
    """
    if not SUBTITLE_ID.fullmatch(track_id):
        raise StreamError(404, "Not a valid subtitle track.")
    item, source = get_media_file(db, media_id)
    track = next((t for t in item.subtitle_tracks or [] if t.get("id") == track_id), None)
    if track is None:
        raise StreamError(404, "This video doesn't have that subtitle track.")
    if not track.get("supported"):
        raise StreamError(422, "This subtitle track is a picture format the browser can't show.")
    if track["kind"] == "external":
        # The file name came from the scanner; check it again anyway.
        name = str(track.get("file") or "")
        if "/" in name or "\\" in name or not name.startswith(source.stem):
            raise StreamError(404, "Not a valid subtitle file.")
        input_path = resolve_inside(media_root(), str(source.parent.relative_to(media_root())), name)
        selector: list[str] = []
    else:
        input_path = source
        selector = ["-map", f"0:s:{int(track['index'])}"]
    if not input_path.is_file():
        raise StreamError(404, "The subtitle file is missing.")

    stat = input_path.stat()
    cache_dir = resolve_inside(hls_dir(media_id), "subtitles")
    cached = cache_dir / f"{track_id}-{stat.st_size}-{int(stat.st_mtime)}.vtt"
    if cached.is_file():
        return cached
    cache_dir.mkdir(parents=True, exist_ok=True)
    temporary = cache_dir / f".{uuid.uuid4().hex}.vtt"
    try:
        result = subprocess.run(
            [
                "ffmpeg",
                "-nostdin",
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-protocol_whitelist",
                "file",
                "-i",
                str(input_path),
                *selector,
                "-f",
                "webvtt",
                str(temporary),
            ],
            shell=False,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=SUBTITLE_TIMEOUT_SECONDS,
            check=False,
        )
        if result.returncode != 0 or not temporary.is_file():
            # The details go to the backend log only (they contain internal paths).
            logger.warning("Subtitle conversion failed: %s", result.stderr.strip()[-1000:])
            raise StreamError(500, "Couldn't convert the subtitles. Details are in the backend logs.")
        os.replace(temporary, cached)  # all at once, so a half-written file is never served
    except subprocess.TimeoutExpired as error:
        raise StreamError(504, "Converting the subtitles took too long.") from error
    finally:
        temporary.unlink(missing_ok=True)
    return cached
