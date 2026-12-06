"""Watch progress: remembering where each person stopped in each video.

Every person (account) has their own progress: one row per person per video.

The player saves your position every few seconds while you watch (and when
you pause or reach the end). Next time you play the same video, it picks up
from there.

Rules:
- A position can't be negative (the request is refused).
- A position past the end of the video is treated as "at the end".
- Reaching 95% of the video counts as finished ("completed"), so the end
  credits don't stop a movie from being marked as watched. A finished video
  starts from the beginning next time.
- Every finish is also written to watch_history (one row per finish), so a
  title stays "watched" after you start it again, and rewatches are counted.
  Seeking back and forth over the 95% mark doesn't count twice: a new finish
  needs half the video's length (at least 10 minutes) since the last one.
"""

from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.models import MediaItem, WatchHistory, WatchProgress

# Watching this share of a video marks it as finished.
COMPLETED_FRACTION = 0.95

# Two finishes of the same video closer together than this share of its
# length (or than MIN_GAP) are one finish: someone seeking around the end.
REWATCH_GAP_FRACTION = 0.5
REWATCH_MIN_GAP = timedelta(minutes=10)


class MediaNotFound(Exception):
    """There's no video with this id in the catalog."""


def _as_dict(media_id: int, row: WatchProgress | None, times_finished: int, last_finished_at) -> dict:
    history = {"times_finished": times_finished, "last_finished_at": last_finished_at}
    if row is None:
        # Never played: start at the beginning.
        return {
            "media_id": media_id,
            "position_seconds": 0.0,
            "duration_seconds": None,
            "completed": False,
            "updated_at": None,
            **history,
        }
    return {
        "media_id": media_id,
        "position_seconds": row.position_seconds,
        "duration_seconds": row.duration_seconds,
        "completed": row.completed,
        "updated_at": row.updated_at,
        **history,
    }


def finish_counts(user_id: int):
    """A subquery: per video, how often this person finished it, and when last.

    Columns: media_id, times_finished, last_finished_at.
    """
    return (
        select(
            WatchHistory.media_id,
            func.count().label("times_finished"),
            func.max(WatchHistory.finished_at).label("last_finished_at"),
        )
        .where(WatchHistory.user_id == user_id)
        .group_by(WatchHistory.media_id)
        .subquery()
    )


def get_progress(db: Session, user_id: int, media_id: int) -> dict:
    """Where this person stopped in a video (position 0 if never played)."""
    if db.get(MediaItem, media_id) is None:
        raise MediaNotFound
    row = db.scalar(select(WatchProgress).where(WatchProgress.media_id == media_id, WatchProgress.user_id == user_id))
    times, last = db.execute(
        select(func.count(), func.max(WatchHistory.finished_at)).where(
            WatchHistory.user_id == user_id, WatchHistory.media_id == media_id
        )
    ).one()
    return _as_dict(media_id, row, times, last)


def _record_finish(db: Session, user_id: int, media_id: int, duration: float | None) -> None:
    """Add a row to watch_history, unless the last finish was only moments ago.

    Callers hold the watch_progress row lock, so two saves crossing 95% at
    the same moment are decided one after the other and add one row.
    """
    now = datetime.now(UTC)
    last = db.scalar(
        select(func.max(WatchHistory.finished_at)).where(
            WatchHistory.user_id == user_id, WatchHistory.media_id == media_id
        )
    )
    gap = max(timedelta(seconds=(duration or 0) * REWATCH_GAP_FRACTION), REWATCH_MIN_GAP)
    if last is not None and now - last < gap:
        return
    db.add(WatchHistory(user_id=user_id, media_id=media_id, finished_at=now))


def new_playback_session(db: Session) -> int:
    """Hand out a new playback session number (one per page load of the player).

    The numbers come from a database counter, so each one is higher than
    every number handed out before it, whatever any computer's clock says.
    """
    number = db.execute(text("SELECT nextval('playback_session_numbers')")).scalar_one()
    db.commit()
    return int(number)


def save_progress(
    db: Session,
    user_id: int,
    media_id: int,
    position_seconds: float,
    player_duration: float | None = None,
    session_number: int | None = None,
    save_seq: int | None = None,
) -> dict:
    """Save where playback is now, and work out whether the video is finished.

    The video's length comes from the catalog (measured by ffprobe). If the
    catalog doesn't know it, the length reported by the player is used.

    Save ordering. Saves can arrive out of order: a slow earlier save may
    land after the final one sent when the tab closed, or after a newer
    page's saves. So every save from the player carries two numbers:
      - its playback session number, handed out by the server when the
        player started (new_playback_session), always increasing;
      - its save number within that session (1, 2, 3, ...).
    A save is applied only if it's newer than the one stored: a higher
    session number wins, and within the same session a higher save number
    wins. The newest save wins even when it's *earlier* in the video (you
    seeked back). Saves without these numbers (e.g. sent by hand with curl)
    are always applied.

    Why server-issued numbers (context for future changes; found by Greptile
    reviews, in two steps):
      - Ordering by the player's clock broke when a computer's clock was set
        back, or between devices whose clocks differ.
      - Ordering by arrival ("a session we haven't seen yet is new") broke
        when an old page's first save arrived late: it looked new, took
        over, and the newer page's saves were then ignored.
    A number from the server's own counter says which page started later,
    with no clock and no guessing from arrival order.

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
        .values(user_id=user_id, media_id=media_id, position_seconds=0.0, completed=False, updated_at=datetime.now(UTC))
        .on_conflict_do_nothing(index_elements=[WatchProgress.user_id, WatchProgress.media_id])
    )
    row = db.scalar(
        select(WatchProgress)
        .where(WatchProgress.media_id == media_id, WatchProgress.user_id == user_id)
        .with_for_update()
    )

    if _is_newest(row, session_number, save_seq):
        if completed and not row.completed:
            _record_finish(db, user_id, media_id, duration)
        row.position_seconds = position
        row.duration_seconds = duration
        row.completed = completed
        row.updated_at = datetime.now(UTC)
    db.commit()
    return get_progress(db, user_id, media_id)


def set_watched(db: Session, user_id: int, media_id: int, watched: bool) -> dict:
    """Mark a video watched (finished) or unwatched (back to the start) by hand.

    Unlike player saves, a choice made by hand always applies; it also resets
    the save-ordering record, so the next playback starts fresh.

    "Mark as unwatched" also forgets every finish of it (watch_history), so
    it really counts as never seen. "Mark as watched" records a finish unless
    it's already marked finished.
    """
    item = db.get(MediaItem, media_id)
    if item is None:
        raise MediaNotFound
    if not watched:
        db.execute(delete(WatchProgress).where(WatchProgress.media_id == media_id, WatchProgress.user_id == user_id))
        db.execute(delete(WatchHistory).where(WatchHistory.media_id == media_id, WatchHistory.user_id == user_id))
        db.commit()
        return get_progress(db, user_id, media_id)
    # Make sure the progress row exists, then lock it, so this and a player
    # save (or a second click) are decided one after the other and record
    # one finish. A row that doesn't exist yet can't be locked.
    db.execute(
        insert(WatchProgress)
        .values(user_id=user_id, media_id=media_id, position_seconds=0.0, completed=False, updated_at=datetime.now(UTC))
        .on_conflict_do_nothing(index_elements=[WatchProgress.user_id, WatchProgress.media_id])
    )
    current = db.scalar(
        select(WatchProgress)
        .where(WatchProgress.media_id == media_id, WatchProgress.user_id == user_id)
        .with_for_update()
    )
    # No row here means a "Mark unwatched" deleted it just now: never seen.
    if current is None or not current.completed:
        db.add(WatchHistory(user_id=user_id, media_id=media_id, finished_at=datetime.now(UTC)))
    position = item.duration_seconds or 0.0
    statement = insert(WatchProgress).values(
        user_id=user_id,
        media_id=media_id,
        position_seconds=position,
        duration_seconds=item.duration_seconds,
        completed=True,
        updated_at=datetime.now(UTC),
    )
    db.execute(
        statement.on_conflict_do_update(
            index_elements=[WatchProgress.user_id, WatchProgress.media_id],
            set_={
                "position_seconds": position,
                "completed": True,
                "updated_at": statement.excluded.updated_at,
                "session_number": None,
                "session_seq": None,
            },
        )
    )
    db.commit()
    # The row loaded above still holds its old values (the upsert went
    # straight to the database), so forget it and read the saved row.
    db.expire_all()
    return get_progress(db, user_id, media_id)


def _is_newest(row: WatchProgress, session_number: int | None, save_seq: int | None) -> bool:
    """Decide whether a save is newer than the stored one, and if so record it."""
    if session_number is None or save_seq is None:
        return True  # saved by hand: always applied, the record is unchanged
    stored = (row.session_number or 0, row.session_seq or 0)
    if (session_number, save_seq) <= stored:
        return False  # an older page's save, or a late save from this page
    row.session_number, row.session_seq = session_number, save_seq
    return True
