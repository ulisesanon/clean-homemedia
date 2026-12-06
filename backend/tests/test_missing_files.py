"""What happens to a video whose file disappears: hidden and kept (with
everyone's progress) instead of deleted, and taken over by a file that
replaced it under a new name. Uses real (tiny) video files and ffprobe, and
a test database (see conftest)."""

import os
import shutil
import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from app import indexer
from app.db import SessionLocal
from app.models import MediaItem, WatchProgress
from tests.conftest import FRONTEND_ORIGIN

pytestmark = [
    pytest.mark.usefixtures("empty_db"),
    pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg and ffprobe"),
]

MEDIA = Path(os.environ["MEDIA_DIR"])


@pytest.fixture(autouse=True)
def empty_media_folder():
    shutil.rmtree(MEDIA, ignore_errors=True)
    MEDIA.mkdir(parents=True)
    yield
    shutil.rmtree(MEDIA, ignore_errors=True)
    MEDIA.mkdir(parents=True)


def make_video(relative_path: str, seconds: int = 1) -> None:
    """A tiny real video file (ffprobe must be able to read it)."""
    path = MEDIA / relative_path
    path.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-loglevel", "error", "-y", "-f", "lavfi", "-i", f"color=c=black:s=64x64:d={seconds}",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )  # fmt: skip


def scan() -> dict:
    with SessionLocal() as db:
        return indexer.scan_media(db)


def item_for(relative_path: str) -> MediaItem | None:
    with SessionLocal() as db:
        return db.scalar(select(MediaItem).where(MediaItem.file_path == relative_path))


def save_progress(client, media_id: int, seconds: float) -> None:
    answer = client.put(
        f"/api/progress/{media_id}", json={"position_seconds": seconds}, headers={"Origin": FRONTEND_ORIGIN}
    )
    assert answer.status_code == 200, answer.text


def listed_ids(client) -> set[int]:
    return {entry["id"] for entry in client.get("/api/media?version=2").json()}


def test_a_missing_file_is_hidden_kept_and_comes_back(admin):
    make_video("Movies/Arrival (2016).mp4", seconds=4)
    make_video("Movies/Heat (1995).mp4")
    scan()
    arrival = item_for("Movies/Arrival (2016).mp4")
    save_progress(admin, arrival.id, 2.0)

    # Gone (say a second drive was unplugged), while other videos remain.
    hidden_away = MEDIA.parent / "arrival-away.mp4"
    shutil.move(MEDIA / "Movies/Arrival (2016).mp4", hidden_away)
    summary = scan()
    assert summary["missing"] == 1 and summary["removed"] == 0
    assert arrival.id not in listed_ids(admin)
    assert item_for("Movies/Arrival (2016).mp4").missing_since is not None

    # Back again: listed, with the progress it had.
    shutil.move(hidden_away, MEDIA / "Movies/Arrival (2016).mp4")
    scan()
    assert arrival.id in listed_ids(admin)
    assert item_for("Movies/Arrival (2016).mp4").missing_since is None
    assert admin.get(f"/api/progress/{arrival.id}").json()["position_seconds"] == 2.0


def test_an_upgraded_episode_keeps_its_entry_and_progress(admin):
    old = "TV/Severance/Season 01/Severance - S01E02 - Half Loop WEBDL-720p.mp4"
    new = "TV/Severance/Season 01/Severance - S01E02 - Half Loop Bluray-1080p.mp4"
    make_video(old, seconds=4)
    make_video("TV/Severance/Season 01/Severance - S01E01 - Good News WEBDL-720p.mp4")
    scan()
    episode = item_for(old)
    save_progress(admin, episode.id, 3.0)

    # Sonarr's upgrade: the old file is replaced by a different file with a new name.
    (MEDIA / old).unlink()
    make_video(new, seconds=5)
    summary = scan()

    assert summary["renamed"] == 1 and summary["missing"] == 0
    moved = item_for(new)
    assert moved is not None and moved.id == episode.id
    assert moved.duration_seconds == pytest.approx(5.0, abs=0.2)  # read from the new file
    assert item_for(old) is None
    assert admin.get(f"/api/progress/{episode.id}").json()["position_seconds"] == 3.0
    assert episode.id in listed_ids(admin)


def test_an_ambiguous_replacement_moves_nothing(admin):
    make_video("Movies/Dune (2021) WEBDL-1080p.mp4")
    make_video("Movies/Heat (1995).mp4")
    scan()
    dune = item_for("Movies/Dune (2021) WEBDL-1080p.mp4")

    # Two new versions of the same film: which one should get the progress? Neither.
    (MEDIA / "Movies/Dune (2021) WEBDL-1080p.mp4").unlink()
    make_video("Movies/Dune (2021) Bluray-1080p.mp4")
    make_video("Movies/Dune (2021) Bluray-2160p.mp4")
    summary = scan()

    assert summary["renamed"] == 0 and summary["missing"] == 1 and summary["added"] == 2
    assert item_for("Movies/Dune (2021) WEBDL-1080p.mp4").id == dune.id


def test_a_film_without_a_year_is_not_matched(admin):
    make_video("Movies/Home Video.mp4")
    make_video("Movies/Heat (1995).mp4")
    scan()
    (MEDIA / "Movies/Home Video.mp4").rename(MEDIA / "Movies/Home Video 2.mp4")
    summary = scan()
    assert summary["renamed"] == 0 and summary["missing"] == 1


def test_missing_for_30_days_is_deleted(admin):
    make_video("Movies/Arrival (2016).mp4")
    make_video("Movies/Heat (1995).mp4")
    scan()
    arrival = item_for("Movies/Arrival (2016).mp4")
    save_progress(admin, arrival.id, 0.5)
    (MEDIA / "Movies/Arrival (2016).mp4").unlink()
    scan()
    with SessionLocal() as db:
        db.get(MediaItem, arrival.id).missing_since = datetime.now(UTC) - timedelta(days=31)
        db.commit()

    summary = scan()
    assert summary["removed"] == 1
    assert item_for("Movies/Arrival (2016).mp4") is None
    with SessionLocal() as db:
        assert db.scalar(select(WatchProgress).where(WatchProgress.media_id == arrival.id)) is None


def test_an_empty_media_folder_hides_nothing(admin):
    make_video("Movies/Heat (1995).mp4")
    scan()
    heat = item_for("Movies/Heat (1995).mp4")
    (MEDIA / "Movies/Heat (1995).mp4").unlink()
    summary = scan()
    assert summary["missing"] == 0
    assert heat.id in listed_ids(admin)


def test_a_long_scan_saves_as_it_goes(monkeypatch):
    """Videos are committed in batches, so a scan stopped halfway keeps what it found."""
    monkeypatch.setattr(indexer, "COMMIT_EVERY_FILES", 2)
    for number in range(1, 6):
        make_video(f"Movies/Film {number} (200{number}).mp4")
    seen_during_scan = []

    def on_commit():
        # Another connection sees the rows already: they were really committed.
        with SessionLocal() as other:
            seen_during_scan.append(len(other.scalars(select(MediaItem)).all()))

    with SessionLocal() as db:
        summary = indexer.scan_media(db, on_commit=on_commit)
    assert summary["added"] == 5
    assert seen_during_scan == [2, 4]
    with SessionLocal() as db:
        assert len(db.scalars(select(MediaItem)).all()) == 5

    # Nothing changed: no in-between commits at all.
    seen_during_scan.clear()
    with SessionLocal() as db:
        assert indexer.scan_media(db, on_commit=on_commit)["unchanged"] == 5
    assert seen_during_scan == []
