"""Watch progress: remembering where you stopped in each video.

The player saves your position every few seconds while you watch (and when
you pause or reach the end). Next time you play the same video, it picks up
from there.

Rules:
- A position can't be negative (the request is refused).
- A position past the end of the video is treated as "at the end".
- Reaching 95% of the video counts as finished ("completed"), so the end
  credits don't stop a movie from being marked as watched. A finished video
  starts from the beginning next time.
"""

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import MediaItem, WatchProgress

# Watching this share of a video marks it as finished.
COMPLETED_FRACTION = 0.95


class MediaNotFound(Exception):
    """There's no video with this id in the catalog."""


def _as_dict(media_id: int, row: WatchProgress | None) -> dict:
    if row is None:
        # Never played: start at the beginning.
        return {
            "media_id": media_id,
            "position_seconds": 0.0,
            "duration_seconds": None,
            "completed": False,
            "updated_at": None,
        }
    return {
        "media_id": media_id,
        "position_seconds": row.position_seconds,
        "duration_seconds": row.duration_seconds,
        "completed": row.completed,
        "updated_at": row.updated_at,
    }


def get_progress(db: Session, media_id: int) -> dict:
    """Where playback stopped in a video (position 0 if never played)."""
    if db.get(MediaItem, media_id) is None:
        raise MediaNotFound
    row = db.scalar(select(WatchProgress).where(WatchProgress.media_id == media_id))
    return _as_dict(media_id, row)


def save_progress(
    db: Session, media_id: int, position_seconds: float, player_duration: float | None = None
) -> dict:
    """Save where playback is now, and work out whether the video is finished.

    The video's length comes from the catalog (measured by ffprobe). If the
    catalog doesn't know it, the length reported by the player is used.
    """
    item = db.get(MediaItem, media_id)
    if item is None:
        raise MediaNotFound

    duration = item.duration_seconds or player_duration or None
    position = position_seconds
    completed = False
    if duration:
        position = min(position, duration)  # can't be past the end
        completed = position >= duration * COMPLETED_FRACTION

    values = {
        "position_seconds": position,
        "duration_seconds": duration,
        "completed": completed,
        "updated_at": datetime.now(UTC),
    }
    # "Insert, or update if this video already has a row", done by the
    # database in one step, so two saves arriving together can't clash.
    statement = insert(WatchProgress).values(media_id=media_id, **values)
    statement = statement.on_conflict_do_update(index_elements=[WatchProgress.media_id], set_=values)
    db.execute(statement)
    db.commit()
    return get_progress(db, media_id)
