"""Simple analytics for the sole administrator dashboard."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app import livetv, media_requests
from app.models import LiveChannel, MediaItem, MediaRequest, User, UserSession, WatchProgress


def _display_title(item: MediaItem) -> str:
    title = item.metadata_title or item.title
    if item.media_type == "episode" and item.show_title:
        return f"{item.metadata_title or item.show_title}: {item.episode_title or item.title}"
    return title


def snapshot(db: Session) -> dict:
    """Numbers and short lists for the admin home screen."""
    now = datetime.now(UTC)
    week_ago = now - timedelta(days=7)

    # Videos whose file went missing are hidden everywhere else (kept for a
    # while, see indexer.remove_missing_files), so they aren't counted here.
    present = MediaItem.missing_since.is_(None)
    movies = db.scalar(select(func.count()).select_from(MediaItem).where(present, MediaItem.media_type == "movie")) or 0
    episodes = (
        db.scalar(select(func.count()).select_from(MediaItem).where(present, MediaItem.media_type == "episode")) or 0
    )
    shows = (
        db.scalar(
            select(func.count(func.distinct(MediaItem.show_title))).where(
                present, MediaItem.media_type == "episode", MediaItem.show_title.is_not(None)
            )
        )
        or 0
    )
    profiles = db.scalar(select(func.count()).select_from(User)) or 0
    kids = db.scalar(select(func.count()).select_from(User).where(User.is_kid.is_(True))) or 0
    adults = profiles - kids

    active_sessions = db.scalar(select(func.count()).select_from(UserSession).where(UserSession.expires_at > now)) or 0

    recent_rows = db.execute(
        select(WatchProgress, User, MediaItem)
        .outerjoin(User, User.id == WatchProgress.user_id)
        .join(MediaItem, MediaItem.id == WatchProgress.media_id)
        .where(WatchProgress.updated_at >= week_ago)
        .order_by(desc(WatchProgress.updated_at))
        .limit(25)
    ).all()

    recent_watching = [
        {
            "media_id": item.id,
            "title": _display_title(item),
            "profile": person.display_name if person else "Unknown",
            "completed": progress.completed,
            "position_seconds": progress.position_seconds,
            "duration_seconds": progress.duration_seconds,
            "updated_at": progress.updated_at,
        }
        for progress, person, item in recent_rows
    ]

    popular = db.execute(
        select(
            MediaItem.id,
            MediaItem.title,
            MediaItem.metadata_title,
            MediaItem.media_type,
            MediaItem.show_title,
            MediaItem.episode_title,
            func.count(WatchProgress.id).label("watches"),
            # Counted in the same query (one query for the whole top ten,
            # instead of one more per title).
            func.count(WatchProgress.id).filter(WatchProgress.completed.is_(True)).label("completions"),
        )
        .join(WatchProgress, WatchProgress.media_id == MediaItem.id)
        .group_by(
            MediaItem.id,
            MediaItem.title,
            MediaItem.metadata_title,
            MediaItem.media_type,
            MediaItem.show_title,
            MediaItem.episode_title,
        )
        .order_by(desc("watches"))
        .limit(10)
    ).all()

    top_titles = []
    for row in popular:
        title = row.metadata_title or row.title
        if row.media_type == "episode" and row.show_title:
            title = f"{row.metadata_title or row.show_title}: {row.episode_title or row.title}"
        top_titles.append(
            {
                "media_id": row.id,
                "title": title,
                "watches": int(row.watches),
                "completions": int(row.completions or 0),
            }
        )

    request_rows = db.execute(select(MediaRequest.status, func.count()).group_by(MediaRequest.status)).all()
    found = {status: int(count) for status, count in request_rows}
    request_counts = {status: found.get(status, 0) for status in ("sent", "pending", "failed", "available")}

    channels = db.scalar(select(func.count()).select_from(LiveChannel)) or 0

    return {
        "library": {
            "movies": int(movies),
            "episodes": int(episodes),
            "shows": int(shows),
            "videos": int(movies + episodes),
        },
        "profiles": {"total": int(profiles), "adults": int(adults), "kids": int(kids)},
        "sessions_active": int(active_sessions),
        "recent_watching": recent_watching,
        "top_titles": top_titles,
        "requests": request_counts,
        # A playlist added on the Live TV page counts too, not only .env's.
        "live_tv": {"configured": livetv.playlist_source(db).origin != "none", "channels": int(channels)},
        "downloaders": media_requests.downloaders_status(),
    }
