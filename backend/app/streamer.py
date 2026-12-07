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
from dataclasses import dataclass, field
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

# Files are sent in 1 MB pieces, so even a 50 GB movie never has to fit in
# memory. Each piece is read in a worker thread; 1 MB (was 128 KB) means 8
# times fewer hand-offs for a high-bitrate film, for 1 MB of memory per viewer.
CHUNK_SIZE = 1024 * 1024

# Longest time one HLS conversion may run before it's stopped (2 hours).
HLS_TIMEOUT_SECONDS = 2 * 60 * 60

# Each HLS segment is about this many seconds long.
HLS_SEGMENT_SECONDS = 4

# The first segments of a real conversion are shorter (2 s), so the
# HLS_START_SEGMENTS needed before playback are ready after ~4 s of video
# instead of ~8 s. Keyframes are forced at 0, 2, 4, 8, 12... to match (see
# _ffmpeg_command). A copied picture still splits at its own keyframes.
HLS_FIRST_SEGMENT_SECONDS = 2

# Data-rate ceiling for "Original quality" conversions (the lower qualities
# have their own, in QUALITY_HEIGHTS). Without it a grainy film could spike
# far above what a remote connection (Starlink upload) can carry. 20 Mbps
# still looks like the original for 1080p and is fine for most 4K.
ORIGINAL_MAX_RATE = "20M"
ORIGINAL_BUFFER_SIZE = "40M"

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
        raise StreamError(
            404, "The video file is missing. Is the drive connected? The library checks again on its own."
        )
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

# Set when the graphics card itself couldn't be used (not visible to the
# container, driver missing...): conversions then use the processor for
# HARDWARE_RETRY_SECONDS, then the card is tried again. Only device and driver
# errors count (_is_device_error); a file the card can't handle (an odd
# format, a damaged file) falls back to the processor for that file alone,
# so one bad file no longer turns the card off for everyone.
HARDWARE_RETRY_SECONDS = 10 * 60
_hardware_failed_until = 0.0  # time.monotonic() value; 0 = not failed

# Phrases FFmpeg prints when the device or driver is unusable, as opposed to
# a problem with one file. Lower case; matched anywhere in FFmpeg's output.
_DEVICE_ERROR_PHRASES = (
    # VAAPI (Intel/AMD)
    "failed to initialise vaapi connection",
    "no va display found",
    "vainitialize failed",
    "drm device",  # "Failed to open DRM device /dev/dri/..."
    "for option 'vaapi_device'",  # the render node is missing or not readable
    # NVENC / CUDA (NVIDIA)
    "cannot load libcuda",
    "cannot load libnvidia-encode",
    # Not "No (NVENC) capable devices found": FFmpeg also prints it when the
    # card is fine but can't do this one file (too big, 10-bit, 4:4:4), and
    # the reason is only logged as a warning, which our -loglevel error hides.
    # Treating it as a file problem costs at most one quick failed attempt per
    # conversion if the card really is unusable; the other way round, one big
    # file would send everything to the processor for 10 minutes (CodeRabbit).
    "cuinit(0) failed",
    "cuda_error_no_device",
    "cuda_error_not_initialized",
    "driver does not support the required nvenc api version",
    # Either
    "device creation failed",
    "failed to create a hardware device",
)


def _is_device_error(stderr: str) -> bool:
    """True when FFmpeg's output says the graphics card or its driver is unusable."""
    text = stderr.lower()
    return any(phrase in text for phrase in _DEVICE_ERROR_PHRASES)


def _mark_hardware_failed() -> None:
    global _hardware_failed_until
    _hardware_failed_until = time.monotonic() + HARDWARE_RETRY_SECONDS


def effective_hw_accel() -> str:
    """The hardware actually used for converting ("none" for a while after a device error)."""
    if TRANSCODE_HW_ACCEL != "none" and time.monotonic() < _hardware_failed_until:
        return "none"
    return TRANSCODE_HW_ACCEL


def _scale(height: int | None, tail: str = "") -> str:
    """The resize filter: even dimensions (H.264 needs them), at most `height` tall."""
    if height is None:
        return "scale=trunc(iw/2)*2:trunc(ih/2)*2" + tail
    return f"scale=-2:trunc(min(ih\\,{height})/2)*2" + tail


def _video_options(accel: str, height: int | None = None) -> tuple[list[str], list[str]]:
    """FFmpeg options for the chosen hardware: (before the input, for the output).

    Every option makes sure the picture size is an even number of pixels,
    which H.264 requires. Every quality caps the data rate (Original at
    ORIGINAL_MAX_RATE).
    """
    if height:
        limit = ["-maxrate", QUALITY_HEIGHTS[height], "-bufsize", QUALITY_HEIGHTS[height]]
    else:
        limit = ["-maxrate", ORIGINAL_MAX_RATE, "-bufsize", ORIGINAL_BUFFER_SIZE]
    if accel == "none":
        # Software encoding with the libx264 encoder. "veryfast" keeps the
        # conversion quick; crf 23 is a good balance of size and quality.
        # "-sc_threshold 0" stops libx264 adding extra keyframes at scene
        # changes; with it, the forced keyframes (2 s twice, then every 4 s; see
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
            # Constant quality: VAAPI ignores -maxrate with -qp, so the
            # Original ceiling doesn't bind here. Switching the rate control
            # needs testing on the hardware first (CodeRabbit review).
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


# Pixel formats browsers play in H.264 (8-bit, 4:2:0). 10-bit ("High 10")
# and 4:2:2/4:4:4 H.264 must be converted.
_COPYABLE_PIXEL_FORMATS = {"yuv420p", "yuvj420p"}
PROBE_TIMEOUT_SECONDS = 30


def _probe_stream(source: Path, selector: str, entries: str) -> dict:
    """One track's details from ffprobe, e.g. ("V:0", "codec_name,pix_fmt"); {} if it can't tell."""
    try:
        result = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-protocol_whitelist",
                "file",
                "-select_streams",
                selector,
                "-show_entries",
                f"stream={entries}",
                "-of",
                "json",
                str(source),
            ],
            shell=False,
            capture_output=True,
            text=True,
            errors="replace",
            timeout=PROBE_TIMEOUT_SECONDS,
            check=False,
        )
        streams = json.loads(result.stdout or "{}").get("streams") or []
        return streams[0] if streams and isinstance(streams[0], dict) else {}
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return {}


def can_copy_audio(source: Path, profile: Profile = Profile()) -> bool:
    """True if the chosen sound track can be kept as it is: AAC, mono or stereo.

    Every browser plays that, and converting sound is surprisingly slow
    (measured: 16 s for a 3-minute film, while copying the picture took 0.3 s).
    Surround AAC is still converted to stereo, as before.
    """
    info = _probe_stream(source, f"a:{profile.audio}", "codec_name,channels")
    channels = info.get("channels")
    return info.get("codec_name") == "aac" and isinstance(channels, int) and 1 <= channels <= 2


def can_copy_video(source: Path, profile: Profile = Profile()) -> bool:
    """True if the picture can be kept as it is ("remuxing"), with only the sound converted.

    Most videos are already H.264, which every browser plays. Copying it
    instead of encoding it again is many times faster and uses almost no
    processor or graphics card, and the picture stays exactly as it was.
    Only for the original size: a lower quality needs a real conversion.
    """
    if profile.height is not None:
        return False
    info = _probe_stream(source, "V:0", "codec_name,pix_fmt")
    return info.get("codec_name") == "h264" and info.get("pix_fmt") in _COPYABLE_PIXEL_FORMATS


def _ffmpeg_command(
    source: Path,
    out_dir: Path,
    profile: Profile = Profile(),
    accel: str | None = None,
    copy_video: bool = False,
    copy_audio: bool = False,
) -> list[str]:
    """Build the FFmpeg command as a list of separate words.

    Passing a list (not one long text line through a shell) means a strange
    file name can never be misread as an extra command.

    copy_video: keep the picture as it is (see can_copy_video). Segments then
    split at the video's own keyframes, so they're about HLS_SEGMENT_SECONDS
    long rather than exactly. copy_audio: keep the sound as it is (see
    can_copy_audio).
    """
    # Stereo AAC sound, which every browser plays. "fast" is FFmpeg's quicker
    # AAC method: several times faster, and still good for stereo at 160k.
    audio = ["-c:a", "copy"] if copy_audio else ["-c:a", "aac", "-aac_coder", "fast", "-b:a", "160k", "-ac", "2"]
    if copy_video:
        input_options, video_options = [], ["-c:v", "copy"]
        keyframes: list[str] = []
    else:
        input_options, video_options = _video_options(accel or effective_hw_accel(), profile.height)
        # Keyframes at 0 and 2 s (the two short first segments), then every
        # 4 s from 4 s on (0, 2, 4, 8, 12...), so every segment splits cleanly.
        first, every = HLS_FIRST_SEGMENT_SECONDS, HLS_SEGMENT_SECONDS
        keyframes = [
            "-force_key_frames",
            f"expr:gte(t,if(lt(n_forced,2),n_forced*{first},(n_forced-1)*{every}))",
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
        *video_options,
        *keyframes,
        *audio,
        # Leave out subtitles for now.
        "-sn",
        "-f",
        "hls",
        "-hls_time",
        str(HLS_SEGMENT_SECONDS),
        # Shorter first segments, so playback can start sooner (see
        # HLS_FIRST_SEGMENT_SECONDS).
        "-hls_init_time",
        str(HLS_FIRST_SEGMENT_SECONDS),
        # A playlist that grows while converting, so playback can start
        # right away (it ends with #EXT-X-ENDLIST when done). temp_file: each
        # segment and playlist update is written under another name first and
        # then renamed, so a half-written file is never served.
        "-hls_playlist_type",
        "event",
        "-hls_flags",
        "temp_file",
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
    # Resolve the video directory (following symlinks and ".." segments) so it
    # can serve as the base that every file written below must stay inside.
    base_real = os.path.realpath(video_dir)
    temporary = video_dir / f"{profile.record}.tmp"
    temporary_real = os.path.realpath(temporary)
    # Guard against path traversal: the temporary file must resolve to a
    # location within the video directory before it is written.
    if os.path.commonpath([base_real, temporary_real]) != base_real:
        raise StreamError(500, "Refusing to write a conversion record outside the cache folder.")
    record_path = video_dir / profile.record
    record_real = os.path.realpath(record_path)
    # Same check for the final record path, which the temporary file is
    # renamed onto, so neither the write nor the rename can escape video_dir.
    if os.path.commonpath([base_real, record_real]) != base_real:
        raise StreamError(500, "Refusing to write a conversion record outside the cache folder.")
    temporary.write_text(json.dumps({"version": version, "source": fingerprint}))
    os.replace(temporary, record_path)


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
    # Versions being converted right now aren't "current" yet; keep them.
    current = _current_versions(video_dir) | (
        _running_versions(int(video_dir.name)) if video_dir.name.isdigit() else set()
    )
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
        if media_id == keep_media_id or is_converting(media_id):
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


def _hls_info(
    media_id: int, version: str, cached: bool, profile: Profile = Profile(), converting: bool = False
) -> dict:
    version_dir = resolve_inside(hls_dir(media_id), version)
    return {
        "media_id": media_id,
        "ready": True,
        "cached": cached,
        # True while the rest is still being converted (the playlist grows).
        "converting": converting,
        "version": version,
        "playlist_url": f"/api/stream/{media_id}/hls/{version}/index.m3u8",
        "segment_count": len(list(version_dir.glob("seg_*.ts"))),
        "hw_accel": effective_hw_accel(),
        "audio_track": profile.audio,
        "max_height": profile.height,
    }


# ---------------------------------------------------------------------------
# Converting while you watch
#
# A conversion runs in the background (a "job"). FFmpeg writes the playlist
# as it goes (an HLS "EVENT" playlist that grows, then ends), so playback
# starts as soon as the first segments exist, instead of after the whole
# video. POST /hls waits only for those first segments.
#
# A job converts into its own version folder (see "HLS conversion versions"),
# which only becomes "current" (used for later requests) once it's complete.
# While it runs, everyone asking for the same video and choice joins it.
# ---------------------------------------------------------------------------

# How many segments must exist before playback starts (about 4 seconds of a
# real conversion, see HLS_FIRST_SEGMENT_SECONDS), and
# the longest POST /hls waits for them before answering "still starting" (the
# player asks again 3 seconds later). Kept short: each waiting request holds
# one of the server's ~40 worker threads (found in code review); it's
# normally ready in 1-2 s.
HLS_START_SEGMENTS = 2
HLS_START_WAIT_SECONDS = 8


@dataclass
class _Job:
    media_id: int
    profile: Profile
    version: str
    folder: Path
    fingerprint: dict
    done: threading.Event = field(default_factory=threading.Event)
    error: StreamError | None = None


_jobs: dict[tuple[int, str], _Job] = {}
_jobs_guard = threading.Lock()


def _running_versions(media_id: int) -> set[str]:
    with _jobs_guard:
        return {job.version for job in _jobs.values() if job.media_id == media_id}


def is_converting(media_id: int) -> bool:
    return bool(_running_versions(media_id))


def prepare_hls(db: Session, media_id: int, profile: Profile = Profile()) -> dict:
    """Make sure HLS files exist for a video, starting a conversion if needed.

    Answers as soon as playback can start: right away for a finished
    conversion, or once the first segments of a running one exist. A
    half-finished conversion is never recorded as current (it only becomes
    current when FFmpeg finishes), and if the source file has changed, it's
    converted again into a new version; the old one stays available for
    anyone still watching it (see "HLS conversion versions" above).
    """
    item, source = get_media_file(db, media_id)
    if profile.audio and profile.audio >= len(item.audio_tracks or []):
        raise StreamError(422, "This video doesn't have that audio track.")
    if profile.height is not None and profile.height not in QUALITY_HEIGHTS:
        raise StreamError(422, f"Quality must be one of {sorted(QUALITY_HEIGHTS)} or original.")
    # Hand the database connection back now: waiting for the first segments
    # shouldn't keep a connection from the shared pool (found by a Greptile review).
    db.close()
    video_dir = hls_dir(media_id)
    fingerprint = _source_fingerprint(source)

    # This video's lock is only held for a moment here (to look up or start a
    # job), never for a conversion: requests waiting on conversions used to
    # tie up the server's worker threads (found by a Greptile review). Tidying
    # up and the cache size check take the same lock, so a video can't be
    # handed to a viewer and deleted at the same time.
    lock = _lock_for(media_id)
    if not lock.acquire(timeout=CACHED_LOCK_WAIT_SECONDS):
        raise StreamError(409, "This video is busy for a moment. It'll be ready soon.")
    try:
        with _jobs_guard:
            job = _jobs.get((media_id, profile.name))
        if job is not None and job.fingerprint != fingerprint:
            # The file was replaced while it's being converted: don't hand out
            # the old one's playlist. The new version is converted once the
            # running job ends; the player asks again meanwhile (code review).
            raise StreamError(409, "This video changed while it was being converted. It'll be ready again soon.")
        if job is None:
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
                job = _start_job(source, video_dir, fingerprint, media_id, profile)
            except BaseException:
                _conversion_slots.release()
                raise
        _mark_used(video_dir)
    finally:
        lock.release()

    _wait_for_first_segments(job)
    if job.error is not None:
        raise job.error
    return _hls_info(media_id, job.version, cached=False, profile=profile, converting=not job.done.is_set())


def _start_job(source: Path, video_dir: Path, fingerprint: dict, media_id: int, profile: Profile) -> _Job:
    """Start converting in the background (holding this video's lock and a conversion slot)."""
    try:
        video_dir.mkdir(parents=True, exist_ok=True)
        version = uuid.uuid4().hex[:16]
        folder = resolve_inside(video_dir, version)
        folder.mkdir()
    except PermissionError as error:
        # Happens if the cache volume was created by an older version that
        # ran as another user (the backend now runs as user 1000, "app").
        raise StreamError(
            500,
            "The transcode cache folder isn't writable. Run `docker compose down`, then "
            "`docker volume rm clean-homemedia_transcode_cache`, then start again.",
        ) from error
    job = _Job(media_id=media_id, profile=profile, version=version, folder=folder, fingerprint=fingerprint)
    # Recorded before the thread starts, so a job that ends at once still
    # removes itself (see _run_job). If the thread can't start, the record is
    # removed again; otherwise later requests would join a job that never
    # runs (found in code review).
    with _jobs_guard:
        _jobs[(media_id, profile.name)] = job
    try:
        threading.Thread(target=_run_job, args=(job, source), name=f"hls-{media_id}", daemon=True).start()
    except BaseException:
        with _jobs_guard:
            _jobs.pop((media_id, profile.name), None)
        shutil.rmtree(folder, ignore_errors=True)
        raise
    return job


def _wait_for_first_segments(job: _Job) -> None:
    """Wait (at most HLS_START_WAIT_SECONDS) until playback can start, or the job ends."""
    playlist = job.folder / "index.m3u8"
    deadline = time.monotonic() + HLS_START_WAIT_SECONDS
    while not job.done.is_set() and time.monotonic() < deadline:
        with contextlib.suppress(OSError):
            if playlist.read_text(errors="replace").count("#EXTINF") >= HLS_START_SEGMENTS:
                return
        job.done.wait(0.25)
    # Out of time with fewer segments than needed: not ready yet, even if the
    # playlist exists (code review). A finished job is ready however short.
    if not job.done.is_set():
        raise StreamError(409, "Still starting the conversion. It'll be ready in a moment.")


def _run_job(job: _Job, source: Path) -> None:
    """The background part of a conversion: run FFmpeg, then make the result current (or clean up)."""
    video_dir = job.folder.parent
    try:
        try:
            result = _run_attempts(source, job.folder, job.profile)
        except subprocess.TimeoutExpired:
            # subprocess.run has already stopped FFmpeg at this point.
            job.error = StreamError(
                504, f"Converting took longer than {HLS_TIMEOUT_SECONDS // 60} minutes and was stopped."
            )
        else:
            if result.returncode != 0:
                # FFmpeg's explanation goes to the backend log only: it contains
                # internal paths the page has no need for (found by a Greptile review).
                logger.warning("FFmpeg failed (exit code %s): %s", result.returncode, result.stderr.strip()[-1000:])
                job.error = StreamError(500, "FFmpeg couldn't convert this video. Details are in the backend logs.")
            elif not (job.folder / "index.m3u8").is_file():
                job.error = StreamError(500, "FFmpeg finished but made no playlist.")
        with _lock_for(job.media_id):
            if job.error is None:
                previous = (_read_current(video_dir, job.profile) or {}).get("version")
                _set_current(video_dir, job.version, job.fingerprint, job.profile)
                if previous and previous != job.version:
                    # Start the old version's grace period (see _clean_up).
                    resolve_inside(video_dir, previous, "replaced").touch()
            else:
                shutil.rmtree(job.folder, ignore_errors=True)
    except Exception:
        logger.exception("HLS conversion of video %d failed unexpectedly", job.media_id)
        job.error = job.error or StreamError(500, "The conversion failed. Details are in the backend logs.")
        shutil.rmtree(job.folder, ignore_errors=True)
    finally:
        with _jobs_guard:
            if _jobs.get((job.media_id, job.profile.name)) is job:
                del _jobs[(job.media_id, job.profile.name)]
        _conversion_slots.release()
        job.done.set()
    if job.error is None:
        _enforce_cache_limit(keep_media_id=job.media_id)


def _attempts(source: Path, profile: Profile) -> list[tuple[str, dict]]:
    """The ways to try converting, fastest first: (description, _ffmpeg_command options).

    1. Copy the picture as it is, if it's already browser-ready H.264.
    2. Convert with the configured hardware (graphics card).
    3. Convert with the processor, if 2 used a graphics card.
    The sound is kept as it is when it's already stereo AAC; a last attempt
    converts it too, in case that was the problem.
    """
    attempts: list[tuple[str, dict]] = []
    copy_audio = can_copy_audio(source, profile)
    if can_copy_video(source, profile):
        attempts.append(("copying the picture", {"copy_video": True, "copy_audio": copy_audio}))
    accel = effective_hw_accel()
    attempts.append((f"converting ({accel})", {"accel": accel, "copy_audio": copy_audio}))
    if accel != "none":
        attempts.append(("converting (processor)", {"accel": "none", "copy_audio": copy_audio}))
    if copy_audio:
        # Last resort: convert the sound too, in case copying it was the problem.
        attempts.append(("converting picture and sound (processor)", {"accel": "none"}))
    return attempts


def _run_attempts(source: Path, work_dir: Path, profile: Profile) -> subprocess.CompletedProcess:
    """Run the attempts in order until one works; returns the last result."""
    attempts = _attempts(source, profile)
    result: subprocess.CompletedProcess | None = None
    for index, (description, options) in enumerate(attempts):
        result = _run_ffmpeg(_ffmpeg_command(source, work_dir, profile, **options))
        if result.returncode == 0:
            if index:
                logger.info("HLS: %s worked after an earlier way failed", description)
            return result
        if options.get("accel", "none") != "none" and _is_device_error(result.stderr):
            # The graphics card itself is unusable (not visible to the
            # container, driver missing...): use the processor for a while
            # instead of failing on the card every time. Any other failure
            # (this one file) just moves on to the processor for this file.
            logger.warning(
                "HLS: the graphics card (%s) isn't usable; using the processor for the next %d minutes",
                options["accel"],
                HARDWARE_RETRY_SECONDS // 60,
            )
            _mark_hardware_failed()
        if (work_dir / "index.m3u8").exists():
            # It failed part-way: segments are out and may be playing, so
            # starting over in this folder would mix two conversions. Report it.
            return result
        if index + 1 < len(attempts):
            logger.warning("HLS: %s failed, trying the next way: %s", description, result.stderr.strip()[-300:])
            for leftover in work_dir.iterdir():
                leftover.unlink(missing_ok=True)
    if result is None:  # no attempt ran (_attempts always returns at least one)
        raise StreamError(500, "The conversion failed. Details are in the backend logs.")
    return result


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
# At most this many subtitle conversions at once (each is an FFmpeg process
# that may read the whole film). More is refused straight away (503) rather
# than queued, so no request thread waits (see the HLS notes in CLAUDE.md).
MAX_SUBTITLE_CONVERSIONS = 4
_subtitle_slots = threading.BoundedSemaphore(MAX_SUBTITLE_CONVERSIONS)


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
    if not _subtitle_slots.acquire(blocking=False):
        raise StreamError(503, "Several subtitles are being prepared already. Try again in a moment.")
    try:
        return _convert_subtitles(input_path, selector, cache_dir, cached)
    finally:
        _subtitle_slots.release()


def _convert_subtitles(input_path: Path, selector: list[str], cache_dir: Path, cached: Path) -> Path:
    """Run FFmpeg to turn one subtitle track into the cached WebVTT file."""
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
