"""The media server's backend: the program the web player talks to.

What it can do so far (Slice 1):
- GET  /health          "Are you alive?" Used by Docker and the web page.
- POST /api/index/scan  Look through the media folder and update the catalog.
- GET  /api/media       List everything in the catalog.

How the catalog works: the scanner (indexer.py) finds video files in the
media folder and uses ffprobe to read facts about each one (length, picture
size, codecs). It saves one row per file in the PostgreSQL database
(models.py). GET /api/media then reads those rows back for the web page.

Streaming and watch progress get added in later steps.
"""

import os
import threading
from contextlib import asynccontextmanager
from datetime import datetime

from fastapi import Depends, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, ConfigDict
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db, init_db
from app.indexer import scan_media
from app.models import MediaItem

# Settings come from environment variables set in docker-compose.yml.
# If one is missing, we fall back to a safe default.
#   TRANSCODE_HW_ACCEL: which graphics hardware FFmpeg may use to convert video.
#                       "none" on the Mac (containers can't use its GPU).
#   MEDIA_DIR:          the folder inside the container where your videos are.
TRANSCODE_HW_ACCEL = os.environ.get("TRANSCODE_HW_ACCEL", "none")
MEDIA_DIR = os.environ.get("MEDIA_DIR", "/media")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    """Runs once when the backend starts: make sure the catalog table exists."""
    init_db()
    yield


app = FastAPI(title="Media Server", lifespan=lifespan)

# The web page runs on port 3000 and the backend on port 8000. Browsers treat
# those as different websites and block the page from reading the backend's
# answers unless the backend says it's allowed ("CORS"). These are the only
# two addresses allowed, both for local development on your own computer.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

# Only one scan may run at a time, so two clicks can't trip over each other.
_scan_lock = threading.Lock()


@app.get("/health")
def health() -> dict:
    """Quick "I'm alive" check.

    Docker calls this every few seconds to decide whether the backend is
    healthy, and the web page calls it to show the backend's status. It only
    reads settings: it never touches the database or your files, so it is
    always fast.
    """
    return {
        "status": "ok",
        "transcode_hw_accel": TRANSCODE_HW_ACCEL,
        "media_dir": MEDIA_DIR,
    }


@app.post("/api/index/scan")
def scan(db: Session = Depends(get_db)) -> dict:
    """Scan the media folder and update the catalog.

    Returns a summary: how many video files were found, how many were added
    to or updated in the catalog, how many were skipped (and why), and how
    many catalog entries were removed because their file is gone.
    """
    if not _scan_lock.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="A scan is already running. Try again when it finishes.")
    try:
        return scan_media(db)
    finally:
        _scan_lock.release()


class MediaItemOut(BaseModel):
    """What one catalog entry looks like when sent to the web page."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    file_path: str
    title: str
    container_format: str | None
    duration_seconds: float | None
    video_codec: str | None
    audio_codec: str | None
    width: int | None
    height: int | None
    file_size_bytes: int
    last_scanned_at: datetime


@app.get("/api/media", response_model=list[MediaItemOut])
def list_media(db: Session = Depends(get_db)) -> list[MediaItem]:
    """List everything in the catalog, sorted A to Z by title (then by id for ties).

    Capital and small letters are sorted together, so "apple" and "Banana"
    come out in the order you'd expect.
    """
    query = select(MediaItem).order_by(func.lower(MediaItem.title), MediaItem.id)
    return list(db.scalars(query))
