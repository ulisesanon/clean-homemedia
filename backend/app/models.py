"""What the media catalog looks like in the database.

Two tables:
- "media_items": one row per video file. The scanner (indexer.py) fills
  these in; the web page reads them through GET /api/media.
- "watch_progress": where you stopped in each video, so playback can
  resume there. Saved by the player through PUT /api/progress/{id}.
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Shared starting point for every table definition."""


class MediaItem(Base):
    __tablename__ = "media_items"

    # A number the database gives each row automatically.
    id: Mapped[int] = mapped_column(primary_key=True)

    # Where the file is, relative to the media folder (for example
    # "Movies/Big Buck Bunny.mp4"). "unique" means each file appears only
    # once: re-scanning updates its row instead of adding a duplicate.
    file_path: Mapped[str] = mapped_column(String(1024), unique=True, index=True)

    # A readable name made from the file name.
    title: Mapped[str] = mapped_column(String(512))

    # The file's container type as FFmpeg reports it (for example "mov,mp4,...").
    container_format: Mapped[str | None] = mapped_column(String(128))

    # Facts read from the file by ffprobe. Any of these can be empty, for
    # example a video with no sound has no audio codec.
    duration_seconds: Mapped[float | None]
    video_codec: Mapped[str | None] = mapped_column(String(64))
    audio_codec: Mapped[str | None] = mapped_column(String(64))
    width: Mapped[int | None]
    height: Mapped[int | None]

    # File size in bytes. BigInteger because video files can be larger than
    # an ordinary number column can hold (over 2 GB).
    file_size_bytes: Mapped[int] = mapped_column(BigInteger)

    # When this file was last checked by the scanner.
    last_scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WatchProgress(Base):
    """Where playback stopped in one video (one row per video)."""

    __tablename__ = "watch_progress"

    id: Mapped[int] = mapped_column(primary_key=True)

    # Which video this is about. "unique" = at most one progress row per
    # video. ondelete="CASCADE" = if the video is removed from the catalog,
    # its progress row is deleted with it automatically.
    media_id: Mapped[int] = mapped_column(
        ForeignKey("media_items.id", ondelete="CASCADE"), unique=True, index=True
    )

    # How far in you got, in seconds.
    position_seconds: Mapped[float]

    # The video's length, if known (used to tell when you've finished).
    duration_seconds: Mapped[float | None]

    # True once you've watched to (or very near) the end.
    completed: Mapped[bool] = mapped_column(default=False)

    # When this was last saved (by the server's clock).
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    # Save ordering (see progress.save_progress). A "playback session" is one
    # page load of the player; it numbers its saves 1, 2, 3, ... so a save
    # that arrives late can be recognized and ignored, without trusting any
    # computer's clock.
    #   session_id:          the session whose saves are accepted now
    #   session_seq:         the highest save number stored from it
    #   superseded_sessions: recent sessions that were taken over by a newer
    #                        one (comma-separated); their late saves are ignored
    session_id: Mapped[str | None] = mapped_column(String(64))
    session_seq: Mapped[int | None] = mapped_column(BigInteger)
    superseded_sessions: Mapped[str | None] = mapped_column(String(700))
