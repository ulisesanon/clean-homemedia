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


# How many taken-over sessions are remembered per video (to ignore their
# late saves). Ten covers any realistic number of tabs/devices in a row.
SUPERSEDED_MEMORY = 10


def save_progress(
    db: Session,
    media_id: int,
    position_seconds: float,
    player_duration: float | None = None,
    session_id: str | None = None,
    save_seq: int | None = None,
) -> dict:
    """Save where playback is now, and work out whether the video is finished.

    The video's length comes from the catalog (measured by ffprobe). If the
    catalog doesn't know it, the length reported by the player is used.

    Save ordering. Saves can arrive out of order: a slow earlier save may
    land after the final one sent when the tab closed. So the player sends,
    with every save, its playback session (one per page load) and a save
    number counting up within that session. The rules:
      - Same session as the one stored: applied only if its number is higher
        than the highest stored, so a late, older save is ignored. The newest
        save wins even when it's *earlier* in the video (you seeked back).
      - A new session (a reload, another tab or device): it takes over, and
        the previous session is remembered as "superseded".
      - A superseded session: ignored, so an old tab's late save can't
        overwrite the newer session's position.
      - No session (e.g. a save sent by hand with curl): always applied.

    Why sessions and numbers instead of timestamps (context for future
    changes; found by Greptile reviews): ordering by the player's clock broke
    when a computer's clock was set back, or between devices whose clocks
    differ: saves after a reload were silently ignored until the clock caught
    up. Counting within a session needs no clock at all.

    Returns what's stored afterwards, which is the newer save if this one
    was ignored.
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

    # Make sure the row exists, then lock it ("FOR UPDATE") so two saves for
    # the same video are decided one after the other, never at the same time.
    db.execute(
        insert(WatchProgress)
        .values(media_id=media_id, position_seconds=0.0, completed=False, updated_at=datetime.now(UTC))
        .on_conflict_do_nothing(index_elements=[WatchProgress.media_id])
    )
    row = db.scalar(select(WatchProgress).where(WatchProgress.media_id == media_id).with_for_update())

    if _should_apply(row, session_id, save_seq):
        row.position_seconds = position
        row.duration_seconds = duration
        row.completed = completed
        row.updated_at = datetime.now(UTC)
    db.commit()
    return get_progress(db, media_id)


def _should_apply(row: WatchProgress, session_id: str | None, save_seq: int | None) -> bool:
    """Decide whether a save is the newest (see save_progress), updating the session record."""
    if session_id is None or save_seq is None:
        return True  # saved by hand: always applied, session record unchanged
    if row.session_id is None:
        row.session_id, row.session_seq = session_id, save_seq
        return True
    if session_id == row.session_id:
        if save_seq <= (row.session_seq or 0):
            return False  # a late save from this same session
        row.session_seq = save_seq
        return True
    superseded = row.superseded_sessions.split(",") if row.superseded_sessions else []
    if session_id in superseded:
        return False  # a late save from a session that was already taken over
    # A new session takes over.
    row.superseded_sessions = ",".join([row.session_id, *superseded][:SUPERSEDED_MEMORY])
    row.session_id, row.session_seq = session_id, save_seq
    return True
