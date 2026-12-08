"""The library as each person sees it: their list, "watched" marks and hidden videos.

The list includes everything the page needs to group shows into seasons,
sort and filter, and build "Continue Watching" and "Recently Added", so the
page doesn't have to ask again for each view.
"""

import base64
import hmac
import os
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import and_, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, defer

from app import auth, images, library, media_requests, progress, streamer
from app.db import get_db
from app.deps import MAX_ROW_ID, MediaId, User, viewable_item
from app.models import HiddenItem, MediaItem, WatchProgress

router = APIRouter()


class MediaItemOut(BaseModel):
    """What one catalog entry looks like when sent to the web page."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    # Only the extension ("mp4"), not the server-side path: the page needs
    # nothing more, and the folder layout and drive names stay on the server.
    file_extension: str
    title: str
    container_format: str | None
    duration_seconds: float | None
    video_codec: str | None
    audio_codec: str | None
    width: int | None
    height: int | None
    file_size_bytes: int
    last_scanned_at: datetime
    added_at: datetime | None
    media_type: str
    show_title: str | None
    season_number: int | None
    episode_number: int | None
    year: int | None
    # Chapters and audio/subtitle track lists are left out: only the playing
    # video needs them (GET /api/media/{id}/tracks). They were 63% of this
    # list, and reading them was about half its time for 5,000 titles.
    tmdb_id: int | None
    tmdb_type: str | None
    metadata_title: str | None
    episode_title: str | None
    overview: str | None
    poster_path: str | None
    backdrop_path: str | None
    genres: list | None
    cast_names: list | None
    rating: float | None
    certification: str | None
    trailer_key: str | None
    # This person's progress (position 0 and not finished if never played).
    position_seconds: float = 0.0
    completed: bool = False
    progress_updated_at: datetime | None = None
    # How many times this person finished it (watch_history), and when last.
    # "Watched" means times_finished > 0, even while a rewatch is in progress.
    times_finished: int = 0
    last_finished_at: datetime | None = None
    hidden: bool = False


def visible_media_query(user, include_hidden: bool = False):
    """Every video this person may see, with their progress, finishes and hidden mark.

    Kids' lock: for a kid, only titles with an allowed age rating.
    """
    finishes = progress.finish_counts(user.id)
    query = (
        select(MediaItem, WatchProgress, HiddenItem.media_id, finishes.c.times_finished, finishes.c.last_finished_at)
        .outerjoin(WatchProgress, and_(WatchProgress.media_id == MediaItem.id, WatchProgress.user_id == user.id))
        .outerjoin(finishes, finishes.c.media_id == MediaItem.id)
        .outerjoin(HiddenItem, and_(HiddenItem.media_id == MediaItem.id, HiddenItem.user_id == user.id))
        # Not sent in the list (see MediaItemOut), so not read from the database either.
        .options(defer(MediaItem.chapters), defer(MediaItem.subtitle_tracks), defer(MediaItem.audio_tracks))
        # Videos whose file has gone missing are hidden (kept for a while; see indexer.remove_missing_files).
        .where(MediaItem.missing_since.is_(None))
        .order_by(func.lower(func.coalesce(MediaItem.metadata_title, MediaItem.title)), MediaItem.id)
    )
    allowed = auth.allowed_certifications(user)
    if allowed is not None:
        query = query.where(MediaItem.certification.in_(allowed))
    if not include_hidden:
        query = query.where(HiddenItem.media_id.is_(None))
    return query


def media_entries(db: Session, query) -> list[MediaItemOut]:
    """The rows as MediaItemOut models, validated once.

    Returned as models (not dicts), so the response_model check that FastAPI
    runs on the answer accepts them as they are instead of checking every
    field again (measured with 5,000 titles: about a third less time).
    """
    results = []
    for item, watch, hidden, times_finished, last_finished_at in db.execute(query):
        entry = MediaItemOut.model_validate(item)
        entry.hidden = hidden is not None
        entry.times_finished = times_finished or 0
        entry.last_finished_at = last_finished_at
        if watch is not None:
            entry.position_seconds = watch.position_seconds
            entry.completed = watch.completed
            entry.progress_updated_at = watch.updated_at
        results.append(entry)
    return results


@router.get("/api/media", response_model=list[MediaItemOut])
def list_media(
    user: User,
    include_hidden: Annotated[bool, Query(description="Also list videos you've hidden")] = False,
    version: Annotated[str | None, Query(description="Catalog response version (currently 2)")] = None,
    db: Session = Depends(get_db),
) -> list[MediaItemOut]:
    """Everything in the library this person may see, with their progress.

    Sorted A to Z by title (capital and small letters together). Hidden
    videos are left out unless include_hidden=true.
    """
    # Older tabs expect fields that this catalog no longer sends.
    if version != "2":
        raise HTTPException(status_code=409, detail="The library API has changed. Reload this page to continue.")
    return media_entries(db, visible_media_query(user, include_hidden))


class WatchedIn(BaseModel):
    watched: bool


class HiddenIn(BaseModel):
    hidden: bool


@router.put("/api/media/{media_id}/watched")
def mark_watched(media_id: MediaId, body: WatchedIn, user: User, db: Session = Depends(get_db)) -> dict:
    """Mark a video watched (finished) or unwatched (starts from the beginning) by hand."""
    viewable_item(db, user, media_id)
    return progress.set_watched(db, user.id, media_id, body.watched)


@router.put("/api/media/{media_id}/hidden")
def mark_hidden(media_id: MediaId, body: HiddenIn, user: User, db: Session = Depends(get_db)) -> dict:
    """Hide a video from your own library (others still see it), or show it again."""
    viewable_item(db, user, media_id)
    if body.hidden:
        db.execute(insert(HiddenItem).values(user_id=user.id, media_id=media_id).on_conflict_do_nothing())
    else:
        db.execute(delete(HiddenItem).where(HiddenItem.user_id == user.id, HiddenItem.media_id == media_id))
    db.commit()
    return {"media_id": media_id, "hidden": body.hidden}


# ---------------------------------------------------------------------------
# Subtitles, search and requests
# ---------------------------------------------------------------------------


@router.get("/api/media/{media_id}/tracks")
def media_tracks(media_id: MediaId, user: User, db: Session = Depends(get_db)) -> dict:
    """One video's chapters, audio tracks and subtitle tracks (for the player)."""
    item = viewable_item(db, user, media_id)
    if item.missing_since is not None:
        # Same rule as the library list: a video whose file is gone isn't shown.
        raise HTTPException(status_code=404, detail="No video with that id in the catalog.")
    return {
        "media_id": item.id,
        "chapters": item.chapters or [],
        "audio_tracks": item.audio_tracks or [],
        "subtitle_tracks": item.subtitle_tracks or [],
    }


@router.get("/api/media/{media_id}/subtitles/{track_id}.vtt")
def subtitles(media_id: MediaId, track_id: str, user: User, db: Session = Depends(get_db)) -> FileResponse:
    """One subtitle track as WebVTT (converted once, then cached)."""
    viewable_item(db, user, media_id)
    path = streamer.subtitle_file(db, media_id, track_id)
    # no-cache: the browser asks again each time, so the kids' lock always runs.
    return FileResponse(path, media_type="text/vtt", headers={"Cache-Control": "private, no-cache"})


@router.get("/api/search")
def search(
    request: Request,
    user: User,
    q: Annotated[str, Query(min_length=2, max_length=100, description="What to look for")],
    db: Session = Depends(get_db),
) -> dict:
    """Search the library and (for adults / Admin search, with a TMDB key) titles you don't have yet."""
    unlocked = auth.admin_unlock_active(db, request.cookies.get(auth.ADMIN_UNLOCK_COOKIE), user)
    return media_requests.search(db, user, q, admin_unlocked=unlocked)


class RequestIn(BaseModel):
    tmdb_id: int = Field(ge=1, le=MAX_ROW_ID)
    media_type: Literal["movie", "tv"]


@router.get("/api/requests")
def requests_list(request: Request, user: User, db: Session = Depends(get_db)) -> dict:
    """Everything people have requested, newest first, and which download apps are connected."""
    unlocked = auth.admin_unlock_active(db, request.cookies.get(auth.ADMIN_UNLOCK_COOKIE), user)
    if user.is_kid and not unlocked:
        raise HTTPException(status_code=403, detail="That isn't available on a kids' profile.")
    return {"requests": media_requests.list_requests(db), **media_requests.downloaders_status()}


@router.post("/api/requests")
def request_title(body: RequestIn, request: Request, user: User, db: Session = Depends(get_db)) -> dict:
    """Request a movie or show: it's sent to Radarr/Sonarr (or saved as pending)."""
    unlocked = auth.admin_unlock_active(db, request.cookies.get(auth.ADMIN_UNLOCK_COOKIE), user)
    if user.is_kid and not unlocked:
        raise HTTPException(status_code=403, detail="That isn't available on a kids' profile.")
    return media_requests.request_title(db, user, body.tmdb_id, body.media_type, admin_unlocked=unlocked)


@router.get("/api/images/{size}/{name}")
def image(size: str, name: str, _user: User) -> FileResponse:
    """A TMDB picture, served from this server's cache (downloaded once)."""
    try:
        path, media_type = images.image_file(size, name)
    except images.ImageError as error:
        raise HTTPException(status_code=error.status_code, detail=error.message) from error
    return FileResponse(path, media_type=media_type, headers={"Cache-Control": "private, max-age=2592000"})


# Set LIBRARY_WEBHOOK_TOKEN to let Sonarr/Radarr say "a download finished"
# (see docs/install-windows.md or docs/install-linux.md). Without it, the webhook is off.
WEBHOOK_TOKEN = os.environ.get("LIBRARY_WEBHOOK_TOKEN", "").strip()


@router.post("/api/hooks/library", status_code=202)
def library_webhook(request: Request) -> dict:
    """Sonarr/Radarr "On Import" webhook: check the library now, not at the next timed check.

    It matters most where file changes aren't reported (Windows drives under
    Docker Desktop, network drives). The token goes in the webhook's
    password field (HTTP basic auth) or an X-Webhook-Token header, never in
    the address (addresses end up in logs). The message itself is ignored:
    the scan works out what's new.
    """
    if not WEBHOOK_TOKEN:
        raise HTTPException(status_code=404, detail="The library webhook is off (set LIBRARY_WEBHOOK_TOKEN).")
    given = request.headers.get("x-webhook-token", "")
    authorization = request.headers.get("authorization", "")
    if authorization.lower().startswith("basic "):
        try:
            given = base64.b64decode(authorization[6:]).decode().partition(":")[2]
        except (ValueError, UnicodeDecodeError):
            given = ""
    if not hmac.compare_digest(given.encode(), WEBHOOK_TOKEN.encode()):
        raise HTTPException(status_code=401, detail="Wrong webhook token.")
    library.request_scan_from_thread()
    return {"scan": "requested"}
