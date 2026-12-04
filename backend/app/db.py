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
        LiveChannel,
        MediaItem,
        ProgramGuideEntry,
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
    ]
    with engine.begin() as connection:
        for statement in statements:
            connection.execute(text(statement))
