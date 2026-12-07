"""Connection to the PostgreSQL database.

PostgreSQL is where the media catalog is stored: one row per video file.
This file only handles connecting to it; what a row looks like is in
models.py.
"""

import logging
import os
import time
from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker

logger = logging.getLogger("uvicorn.error")

# The database address, set in docker-compose.yml. It includes the user name,
# password, host ("db", the database container) and database name.
DATABASE_URL = os.environ.get(
    "DATABASE_URL",
    "postgresql+psycopg://mediauser:changeme_local_dev@localhost:5432/mediaserver",
)

# The "engine" keeps a small pool of open connections to PostgreSQL and
# reuses them. pool_pre_ping checks a connection still works before using it,
# so a database restart doesn't cause confusing errors.
engine = create_engine(DATABASE_URL, pool_pre_ping=True)

# A "session" is one conversation with the database: read some rows, change
# some rows, then save (commit) or cancel (rollback).
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """Give one web request its own database session, and always close it.

    FastAPI runs the code before "yield" when a request starts and the code
    after it when the request ends, even if something went wrong, so a
    connection is never left open.
    """
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


def init_db(attempts: int = 10, wait_seconds: float = 2.0) -> None:
    """Create the database tables on startup if they don't exist yet.

    Safe to run every time: tables that already exist (and their data) are
    left untouched; new tables (like watch_progress) are added.

    On the very first start, PostgreSQL can take a few extra seconds to
    accept connections, so this tries again a few times (2 seconds apart)
    before giving up.
    """
    # Every table definition must be loaded before creating the tables.
    from app.models import (  # noqa: F401
        Base,
        HiddenItem,
        LiveChannel,
        MediaItem,
        MediaRequest,
        ProgramGuideEntry,
        User,
        UserSession,
        WatchHistory,
        WatchPartyMember,
        WatchPartyRoom,
        WatchProgress,
    )

    for attempt in range(1, attempts + 1):
        try:
            Base.metadata.create_all(bind=engine)
            _add_missing_columns()
            return
        except OperationalError:
            if attempt == attempts:
                raise
            logger.warning("Database not ready yet (try %d of %d); retrying in %.0f s", attempt, attempts, wait_seconds)
            time.sleep(wait_seconds)


def _add_missing_columns() -> None:
    """Add columns that were introduced after a table was first created.

    create_all() only creates missing *tables*; it never changes a table that
    already exists. So a database made by an earlier version would lack new
    columns. Each statement below is safe to run every time ("IF NOT
    EXISTS"), and existing data is kept.

    Context for future changes: this small list is fine for a column or two.
    Once table changes become more frequent or complex (renames, data
    changes), switch to Alembic migrations (already installed) instead.
    """
    statements = [
        # For ordering progress saves (see progress.save_progress): a counter
        # that hands out playback session numbers, always increasing, and the
        # columns that record the newest save stored for each video.
        "CREATE SEQUENCE IF NOT EXISTS playback_session_numbers",
        "ALTER TABLE watch_progress ADD COLUMN IF NOT EXISTS session_number BIGINT",
        "ALTER TABLE watch_progress ADD COLUMN IF NOT EXISTS session_seq BIGINT",
        # Automatic library, shows, tracks and metadata (see models.MediaItem).
        *(
            f"ALTER TABLE media_items ADD COLUMN IF NOT EXISTS {column}"
            for column in (
                "file_mtime DOUBLE PRECISION",
                "added_at TIMESTAMPTZ",
                "media_type VARCHAR(16) NOT NULL DEFAULT 'movie'",
                "show_title VARCHAR(512)",
                "season_number INTEGER",
                "episode_number INTEGER",
                "year INTEGER",
                "chapters JSON",
                "subtitle_tracks JSON",
                "audio_tracks JSON",
                "tmdb_id INTEGER",
                "tmdb_type VARCHAR(8)",
                "metadata_title VARCHAR(512)",
                "episode_title VARCHAR(512)",
                "overview TEXT",
                "poster_path VARCHAR(255)",
                "backdrop_path VARCHAR(255)",
                "genres JSON",
                "cast_names JSON",
                "rating DOUBLE PRECISION",
                "certification VARCHAR(16)",
                "trailer_key VARCHAR(64)",
                "metadata_status VARCHAR(16)",
                "metadata_checked_at TIMESTAMPTZ",
                "missing_since TIMESTAMPTZ",
            )
        ),
        # Live TV: which channels came from your own playlist file (see models.LiveChannel).
        "ALTER TABLE live_channels ADD COLUMN IF NOT EXISTS from_local_file BOOLEAN NOT NULL DEFAULT FALSE",
        # Watch Party: whose member each row is (see models.WatchPartyMember).
        "ALTER TABLE watch_party_members ADD COLUMN IF NOT EXISTS user_id INTEGER"
        " REFERENCES users(id) ON DELETE SET NULL",
        "CREATE INDEX IF NOT EXISTS ix_media_items_added_at ON media_items (added_at)",
        "CREATE INDEX IF NOT EXISTS ix_media_items_show_title ON media_items (show_title)",
        "CREATE INDEX IF NOT EXISTS ix_media_items_tmdb_id ON media_items (tmdb_id)",
        "UPDATE media_items SET added_at = last_scanned_at WHERE added_at IS NULL",
        # Watch progress per person: one row per (person, video) instead of
        # one per video. Old rows get their owner when the first account is
        # created (auth.create_first_admin).
        "ALTER TABLE watch_progress ADD COLUMN IF NOT EXISTS user_id INTEGER REFERENCES users(id) ON DELETE CASCADE",
        "DROP INDEX IF EXISTS ix_watch_progress_media_id",
        "CREATE INDEX IF NOT EXISTS ix_watch_progress_media_id ON watch_progress (media_id)",
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_watch_progress_user_media ON watch_progress (user_id, media_id)",
        # Living-room PINs replaced long passwords. Accounts from before keep
        # their password: when the columns are first added, every existing
        # row asks for a secret (uses_pin) and that secret is its old
        # password (password_login), so upgrading never opens an account.
        # Only done once, when uses_pin doesn't exist yet.
        """
        DO $$
        BEGIN
          IF NOT EXISTS (
            SELECT 1 FROM information_schema.columns
            WHERE table_schema = current_schema() AND table_name = 'users' AND column_name = 'uses_pin'
          ) THEN
            ALTER TABLE users ADD COLUMN uses_pin BOOLEAN NOT NULL DEFAULT TRUE;
            ALTER TABLE users ADD COLUMN password_login BOOLEAN NOT NULL DEFAULT TRUE;
            ALTER TABLE users ALTER COLUMN password_login SET DEFAULT FALSE;
          END IF;
        END $$
        """,
        # A database that ran an early test version of PINs has uses_pin but
        # not password_login.
        "ALTER TABLE users ADD COLUMN IF NOT EXISTS password_login BOOLEAN NOT NULL DEFAULT FALSE",
        # Watch history (Slice 3): titles finished before the table existed
        # get one row each, dated by their last save. Only where the person
        # has no history for that video yet, so running it again adds nothing.
        """
        INSERT INTO watch_history (user_id, media_id, finished_at)
        SELECT p.user_id, p.media_id, p.updated_at FROM watch_progress p
        WHERE p.completed AND p.user_id IS NOT NULL
          AND NOT EXISTS (
            SELECT 1 FROM watch_history h WHERE h.user_id = p.user_id AND h.media_id = p.media_id
          )
        """,
    ]
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
