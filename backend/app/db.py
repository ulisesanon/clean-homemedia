"""Connection to the PostgreSQL database.

PostgreSQL is where the media catalog is stored: one row per video file.
This file only handles connecting to it; what a row looks like is in
models.py.
"""

import os
from collections.abc import Iterator

from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker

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


def init_db() -> None:
    """Create the database tables on startup if they don't exist yet.

    Safe to run every time: tables that already exist (and their data) are
    left untouched.
    """
    # Imported here so the table definitions are loaded before creating them.
    from app.models import Base

    Base.metadata.create_all(bind=engine)
