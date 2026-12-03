"""What the media catalog looks like in the database.

Each video file becomes one row in the "media_items" table. The scanner
(indexer.py) fills these rows in; the web page reads them through
GET /api/media.
"""

from datetime import datetime

from sqlalchemy import BigInteger, DateTime, String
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
