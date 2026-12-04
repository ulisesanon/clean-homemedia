"""Posters and pictures, kept on this server.

TMDB pictures (posters, backgrounds, episode stills) are downloaded once from
TMDB's image server and kept in the cache folder, then served from here:
  - browsing stays fast, and works even when the internet is down;
  - the browser never contacts TMDB itself (only this server does).

Posters of newly matched videos are downloaded in the background right away
(metadata.py); other pictures the first time someone looks at them.

Safety: only picture names shaped like TMDB's ("abc123.jpg") and TMDB's own
sizes are accepted, and only TMDB's image server is ever contacted, so these
addresses can't be used to make the server fetch anything else.
"""

import logging
import os
import re
import uuid
from pathlib import Path

import httpx

from app.streamer import TRANSCODE_CACHE_DIR

logger = logging.getLogger("uvicorn.error")

IMAGE_BASE_URL = os.environ.get("TMDB_IMAGE_BASE_URL", "https://image.tmdb.org/t/p").rstrip("/")
SIZES = {"w185", "w342", "w780", "w1280"}
NAME = re.compile(r"^[A-Za-z0-9_-]{1,100}\.(jpg|jpeg|png|webp)$", re.ASCII)
MAX_BYTES = 10 * 1024 * 1024
TIMEOUTS = httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)
MEDIA_TYPES = {"jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png", "webp": "image/webp"}


class ImageError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


def cache_dir() -> Path:
    return Path(TRANSCODE_CACHE_DIR) / "images"


def image_file(size: str, name: str) -> tuple[Path, str]:
    """The cached picture (downloading it first if needed), and its type."""
    if size not in SIZES or not NAME.fullmatch(name):
        raise ImageError(404, "Not a valid picture.")
    folder = cache_dir() / size
    path = folder / name
    if not path.is_file():
        _download(size, name, folder, path)
    return path, MEDIA_TYPES[name.rsplit(".", 1)[1].lower()]


def _download(size: str, name: str, folder: Path, path: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    temporary = folder / f".{uuid.uuid4().hex}.part"
    try:
        with (
            httpx.Client(timeout=TIMEOUTS) as client,
            client.stream("GET", f"{IMAGE_BASE_URL}/{size}/{name}") as response,
        ):
            if response.status_code == 404:
                raise ImageError(404, "TMDB doesn't have that picture.")
            if response.status_code >= 400:
                raise ImageError(502, f"TMDB's image server answered HTTP {response.status_code}.")
            data = bytearray()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > MAX_BYTES:
                    raise ImageError(502, "That picture is unexpectedly large.")
        temporary.write_bytes(data)
        os.replace(temporary, path)  # all at once: a half-downloaded picture is never served
    except httpx.TimeoutException as error:
        raise ImageError(504, "TMDB's image server didn't answer in time.") from error
    except httpx.HTTPError as error:
        raise ImageError(502, "Couldn't reach TMDB's image server.") from error
    finally:
        temporary.unlink(missing_ok=True)


def prefetch(poster_paths: list[str]) -> None:
    """Download posters ahead of time (errors are ignored; they're fetched on demand later)."""
    for poster in poster_paths:
        try:
            image_file("w342", poster.lstrip("/"))
        except ImageError:
            pass
        except OSError as error:
            logger.warning("Images: couldn't save a poster (%s)", error)
            return
