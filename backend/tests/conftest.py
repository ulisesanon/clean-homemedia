"""Shared set-up for the backend tests.

Two kinds of tests live here:

- Plain tests of one function (file names, byte ranges, playlists). They
  need nothing installed besides Python.
- Tests of the running backend against a real PostgreSQL database (sign-in,
  progress saving). They need a database to talk to:

    TEST_DATABASE_URL=postgresql+psycopg://mediauser@localhost:5432/mediaserver_test
    PGPASSWORD=...

  The default is the address above. When no database answers there, those
  tests are skipped (so the plain tests still run anywhere); in CI a
  PostgreSQL service is always started, and REQUIRE_DATABASE=1 turns a
  missing database into a failure instead of a skip.

The tables are dropped and created again before each database test, so
every test starts from an empty library. The database's name must end in
"_test" (checked), and one test database should be used by one run at a
time: never point TEST_DATABASE_URL at the real database.
"""

import os
import tempfile
from collections.abc import Iterator

import pytest

# Settings must be in place before the app is imported: its modules read
# them at import time.
_TMP = tempfile.mkdtemp(prefix="media-server-tests-")
os.environ.setdefault("TEST_DATABASE_URL", "postgresql+psycopg://mediauser@localhost:5432/mediaserver_test")
os.environ["DATABASE_URL"] = os.environ["TEST_DATABASE_URL"]
# Always temporary folders, even if the real ones are set in the environment:
# the tests write videos into the media folder and empty parts of the cache.
os.environ["MEDIA_DIR"] = os.path.join(_TMP, "media")
os.environ["TRANSCODE_CACHE_DIR"] = os.path.join(_TMP, "cache")
os.environ.pop("LIVE_TV_M3U_URL", None)
os.environ.pop("TMDB_API_KEY", None)
os.makedirs(os.environ["MEDIA_DIR"], exist_ok=True)

# The page's own address, as the backend expects it in the Origin header.
FRONTEND_ORIGIN = "http://localhost:3000"


def _database_reachable() -> bool:
    from sqlalchemy import text
    from sqlalchemy.exc import OperationalError

    from app.db import engine

    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return True
    except OperationalError:
        return False


def _database_name(url: str) -> str:
    return url.rsplit("/", 1)[-1].split("?")[0]


@pytest.fixture(scope="session")
def database() -> None:
    """Skip (or fail, with REQUIRE_DATABASE=1) when no test database answers.

    The tests wipe every table, so the database's name must end in "_test":
    a slip in TEST_DATABASE_URL must not be able to empty the real one.
    """
    url = os.environ["TEST_DATABASE_URL"]
    if not _database_name(url).endswith("_test"):
        pytest.fail(f"refusing to run against {_database_name(url)!r}: the test database's name must end in _test")
    if not _database_reachable():
        message = f"no test database at {os.environ['TEST_DATABASE_URL']} (set TEST_DATABASE_URL / PGPASSWORD)"
        if os.environ.get("REQUIRE_DATABASE") == "1":
            pytest.fail(message)
        pytest.skip(message)


@pytest.fixture
def empty_db(database) -> Iterator[None]:
    """A freshly created, empty set of tables for one test."""
    from app.db import engine, init_db
    from app.models import Base

    Base.metadata.drop_all(bind=engine)
    with engine.begin() as connection:
        from sqlalchemy import text

        connection.execute(text("DROP SEQUENCE IF EXISTS playback_session_numbers"))
    init_db(attempts=1)
    yield


@pytest.fixture
def client(empty_db):
    """The backend as the web page sees it, with no one signed in.

    The app's start-up tasks (library watching, Live TV refresh) are not
    started: the tests set up exactly the rows they need.
    """
    from fastapi.testclient import TestClient

    from app.main import app

    # Not "with TestClient(...)": that would run the app's start-up (lifespan),
    # which starts the folder watcher and the other background tasks.
    yield TestClient(app, base_url="http://localhost")


# The first account's PIN in tests (see the admin fixture). It is profile 1.
ADMIN_PIN = "2468"


def sign_in(client, profile_id: int, pin: str | None = None, password: str | None = None):
    """Sign in on Who's watching: pick a profile and enter its PIN (if any)."""
    body: dict = {"profile_id": profile_id}
    if pin:
        body["pin"] = pin
    if password:
        body["password"] = password
    return client.post("/api/auth/login", json=body, headers={"Origin": FRONTEND_ORIGIN})


@pytest.fixture
def admin(client):
    """The same client, signed in as the first (administrator) account."""
    from app import auth

    answer = client.post(
        "/api/auth/setup",
        json={"username": "ulises", "display_name": "ulises", "pin": ADMIN_PIN, "setup_code": auth.SETUP_CODE},
        headers={"Origin": FRONTEND_ORIGIN},
    )
    assert answer.status_code == 201, answer.text
    return client


def add_video(title: str = "Test film", **fields) -> int:
    """Put one video row in the catalog (no file needed) and return its id."""
    from datetime import UTC, datetime

    from app.db import SessionLocal
    from app.models import MediaItem

    values = {
        "file_path": f"{title}.mp4",
        "title": title,
        "container_format": "mov,mp4,m4a,3gp,3g2,mj2",
        "duration_seconds": 100.0,
        "video_codec": "h264",
        "audio_codec": "aac",
        "width": 1280,
        "height": 720,
        "file_size_bytes": 1000,
        "last_scanned_at": datetime.now(UTC),
        "added_at": datetime.now(UTC),
        "media_type": "movie",
    }
    values.update(fields)
    with SessionLocal() as db:
        item = MediaItem(**values)
        db.add(item)
        db.commit()
        return item.id
