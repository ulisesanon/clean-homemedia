"""HLS conversion jobs and the transcode cache limit (streamer.py).

FFmpeg itself is replaced by a stand-in (_run_attempts) that writes a
playlist and segments into the job's folder and finishes when the test says
so. That keeps these tests fast and leaves out the hardware/processor
fallback, which is tested on its own.
"""

import os
import shutil
import subprocess
import threading
import time
from pathlib import Path

import pytest

from app import streamer
from app.db import SessionLocal
from tests.conftest import add_video

pytestmark = pytest.mark.usefixtures("empty_db", "empty_cache")


@pytest.fixture
def empty_cache():
    """Video ids start at 1 again in every test, so their old conversions must go too."""
    root = streamer.cache_root()
    if root.is_dir():
        for child in root.iterdir():
            if child.name.isdigit():
                shutil.rmtree(child)


class FakeFfmpeg:
    """Stands in for streamer._run_attempts.

    segments: how many segments to write straight away.
    exit_code: what "FFmpeg" returns when it finishes.
    hold: when set, the conversion keeps running until release() is called.
    """

    def __init__(self, segments: int = 2, exit_code: int = 0, hold: bool = False):
        self.segments = segments
        self.exit_code = exit_code
        self.finish = threading.Event()
        if not hold:
            self.finish.set()
        self.calls = 0
        self._lock = threading.Lock()

    def __call__(self, source: Path, work_dir: Path, profile: streamer.Profile):
        with self._lock:
            self.calls += 1
        lines = ["#EXTM3U", "#EXT-X-VERSION:3", "#EXT-X-TARGETDURATION:4", "#EXT-X-PLAYLIST-TYPE:EVENT"]
        for number in range(self.segments):
            (work_dir / f"seg_{number:03d}.ts").write_bytes(b"\0" * 188)
            lines += ["#EXTINF:2.000000,", f"seg_{number:03d}.ts"]
        (work_dir / "index.m3u8").write_text("\n".join(lines) + "\n")
        self.finish.wait(10)
        if self.exit_code == 0:
            (work_dir / "index.m3u8").write_text("\n".join([*lines, "#EXT-X-ENDLIST"]) + "\n")
        return subprocess.CompletedProcess([], self.exit_code, "", "fake ffmpeg failed" if self.exit_code else "")

    def release(self) -> None:
        self.finish.set()


@pytest.fixture
def fake_ffmpeg(monkeypatch):
    """Install a FakeFfmpeg (replace it via .set(...)); waits for every job at the end."""
    holder = {"fake": FakeFfmpeg()}
    monkeypatch.setattr(streamer, "_run_attempts", lambda *args: holder["fake"](*args))

    class Control:
        def set(self, fake: FakeFfmpeg) -> FakeFfmpeg:
            holder["fake"] = fake
            return fake

    yield Control()
    holder["fake"].release()
    _wait_for_no_jobs()


def _wait_for_no_jobs(timeout: float = 10) -> None:
    """Wait until every job's thread has ended, cache size check included.

    A job leaves _jobs (and sets done) before its cache size check runs, so
    waiting on those alone could let a check still hold _cache_limit_guard
    when the next test starts (CodeRabbit review).
    """
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if not any(t.name.startswith("hls-") and t.is_alive() for t in threading.enumerate()):
            return
        time.sleep(0.02)
    raise AssertionError("an HLS job never finished")


def _wait_for_job_end(media_id: int) -> None:
    _wait_for_no_jobs()


def _video_with_file(name: str = "film.mp4") -> int:
    path = Path(streamer.MEDIA_DIR) / name
    path.write_bytes(b"not really a video")
    return add_video(name.rsplit(".", 1)[0], file_path=name)


def _prepare(media_id: int, profile: streamer.Profile = streamer.Profile()) -> dict:
    with SessionLocal() as db:
        return streamer.prepare_hls(db, media_id, profile)


def test_finished_conversion_becomes_current_and_is_reused(fake_ffmpeg):
    media_id = _video_with_file()
    first = _prepare(media_id)
    _wait_for_job_end(media_id)
    assert first["cached"] is False
    assert first["playlist_url"] == f"/api/stream/{media_id}/hls/{first['version']}/index.m3u8"
    assert streamer.current_version(media_id) == first["version"]

    again = _prepare(media_id)
    assert again["cached"] is True
    assert again["version"] == first["version"]


def test_playback_starts_while_converting_and_others_join_the_same_job(fake_ffmpeg):
    fake = fake_ffmpeg.set(FakeFfmpeg(segments=2, hold=True))
    media_id = _video_with_file()
    first = _prepare(media_id)
    assert first["converting"] is True
    assert first["segment_count"] == 2
    # Not current yet: a half-finished conversion is never recorded as current.
    with pytest.raises(streamer.StreamError) as error:
        streamer.current_version(media_id)
    assert error.value.status_code == 404

    second = _prepare(media_id)
    assert second["version"] == first["version"]
    assert fake.calls == 1  # joined, not started again

    fake.release()
    _wait_for_job_end(media_id)
    assert streamer.current_version(media_id) == first["version"]


def test_not_enough_segments_yet_answers_409(fake_ffmpeg, monkeypatch):
    monkeypatch.setattr(streamer, "HLS_START_WAIT_SECONDS", 0.3)
    fake_ffmpeg.set(FakeFfmpeg(segments=1, hold=True))
    media_id = _video_with_file()
    with pytest.raises(streamer.StreamError) as error:
        _prepare(media_id)
    assert error.value.status_code == 409
    assert streamer.is_converting(media_id)  # the job keeps going; the player asks again


def test_failed_conversion_is_reported_and_its_folder_removed(fake_ffmpeg):
    fake_ffmpeg.set(FakeFfmpeg(segments=0, exit_code=1))
    media_id = _video_with_file()
    with pytest.raises(streamer.StreamError) as error:
        _prepare(media_id)
    assert error.value.status_code == 500
    assert "fake ffmpeg failed" not in error.value.message  # FFmpeg's output goes to the log only
    _wait_for_job_end(media_id)
    video_dir = streamer.hls_dir(media_id)
    assert not (video_dir / "current.json").exists()
    assert [p for p in video_dir.iterdir() if p.is_dir()] == []


def test_changed_source_gets_a_new_version_and_the_old_one_is_kept(fake_ffmpeg):
    media_id = _video_with_file()
    old = _prepare(media_id)["version"]
    _wait_for_job_end(media_id)

    source = Path(streamer.MEDIA_DIR) / "film.mp4"
    source.write_bytes(b"a different, longer file")
    new = _prepare(media_id)["version"]
    _wait_for_job_end(media_id)

    assert new != old
    assert streamer.current_version(media_id) == new
    old_dir = streamer.hls_dir(media_id) / old
    # Kept (for viewers still on it) and marked, so it's removed after the grace period.
    assert (old_dir / "index.m3u8").is_file()
    assert (old_dir / "replaced").is_file()
    assert streamer.hls_file(media_id, "index.m3u8", old).is_file()


def test_old_version_is_removed_after_the_grace_period(fake_ffmpeg):
    media_id = _video_with_file()
    old = _prepare(media_id)["version"]
    _wait_for_job_end(media_id)
    (Path(streamer.MEDIA_DIR) / "film.mp4").write_bytes(b"replaced file")
    _prepare(media_id)
    _wait_for_job_end(media_id)

    marker = streamer.hls_dir(media_id) / old / "replaced"
    long_ago = time.time() - streamer.KEEP_OLD_VERSIONS_SECONDS - 60
    os.utime(marker, (long_ago, long_ago))
    assert _prepare(media_id)["cached"] is True  # tidies up on the way
    assert not (streamer.hls_dir(media_id) / old).exists()


def test_a_third_conversion_waits_for_a_free_slot(fake_ffmpeg):
    fake = fake_ffmpeg.set(FakeFfmpeg(segments=2, hold=True))
    ids = [_video_with_file(f"film{n}.mp4") for n in range(streamer.MAX_PARALLEL_CONVERSIONS + 1)]
    for media_id in ids[:-1]:
        _prepare(media_id)
    with pytest.raises(streamer.StreamError) as error:
        _prepare(ids[-1])
    assert error.value.status_code == 503
    fake.release()
    _wait_for_no_jobs()
    assert _prepare(ids[-1])["ready"] is True  # a slot is free again


def test_hls_file_names_and_versions_are_strict(fake_ffmpeg):
    media_id = _video_with_file()
    version = _prepare(media_id)["version"]
    _wait_for_job_end(media_id)
    for name, ver in [
        ("../current.json", version),
        ("index.m3u8", "../../etc"),
        ("seg_000.ts/../../x", version),
        ("current.json", version),
        ("index.m3u8", "0123456789ABCDEF"),  # capitals aren't a version
    ]:
        with pytest.raises(streamer.StreamError) as error:
            streamer.hls_file(media_id, name, ver)
        assert error.value.status_code == 404


# ---------------------------------------------------------------------------
# Cache size limit
# ---------------------------------------------------------------------------


def _cached_video(media_id: int, size: int, last_used_ago: float) -> Path:
    folder = streamer.cache_root() / str(media_id)
    (folder / "0123456789abcdef").mkdir(parents=True)
    (folder / "0123456789abcdef" / "seg_000.ts").write_bytes(b"\0" * size)
    marker = folder / "last_used"
    marker.touch()
    moment = time.time() - last_used_ago
    os.utime(marker, (moment, moment))
    return folder


@pytest.fixture
def small_cache(monkeypatch):
    monkeypatch.setattr(streamer, "TRANSCODE_CACHE_MAX_BYTES", 2500)
    yield


def test_cache_limit_removes_least_recently_used_first(small_cache):
    old = streamer.KEEP_OLD_VERSIONS_SECONDS + 3600
    oldest = _cached_video(901, 1000, old + 200)
    older = _cached_video(902, 1000, old + 100)
    newest = _cached_video(903, 1000, old)
    streamer._enforce_cache_limit(keep_media_id=0)
    assert not oldest.exists()  # 3000 > 2500: one removal is enough
    assert older.exists()
    assert newest.exists()


def test_cache_limit_skips_kept_recent_and_converting_videos(small_cache):
    old = streamer.KEEP_OLD_VERSIONS_SECONDS + 3600
    just_converted = _cached_video(911, 1000, old + 300)
    converting = _cached_video(912, 1000, old + 200)
    recently_watched = _cached_video(913, 1000, 60)
    removable = _cached_video(914, 1000, old)

    job = streamer._Job(
        media_id=912, profile=streamer.Profile(), version="fedcba9876543210", folder=converting, fingerprint={}
    )
    with streamer._jobs_guard:
        streamer._jobs[(912, "default")] = job
    try:
        streamer._enforce_cache_limit(keep_media_id=911)
    finally:
        with streamer._jobs_guard:
            streamer._jobs.pop((912, "default"), None)

    assert just_converted.exists()
    assert converting.exists()
    assert recently_watched.exists()
    assert not removable.exists()


def test_cache_limit_skips_a_video_being_handed_out(small_cache):
    old = streamer.KEEP_OLD_VERSIONS_SECONDS + 3600
    busy = _cached_video(921, 3000, old)
    lock = streamer._lock_for(921)
    with lock:  # e.g. prepare_hls is giving it to a viewer right now
        streamer._enforce_cache_limit(keep_media_id=0)
    assert busy.exists()
    streamer._enforce_cache_limit(keep_media_id=0)
    assert not busy.exists()


def test_cache_under_the_limit_is_left_alone(small_cache, monkeypatch):
    monkeypatch.setattr(streamer, "TRANSCODE_CACHE_MAX_BYTES", 10_000)
    folder = _cached_video(931, 1000, streamer.KEEP_OLD_VERSIONS_SECONDS * 10)
    streamer._enforce_cache_limit(keep_media_id=0)
    assert folder.exists()
