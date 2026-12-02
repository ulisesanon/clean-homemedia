"""Slow work (database locks, scans, a sleeping drive) must never hold up other requests."""

import sqlite3
import threading
import time
from pathlib import Path

from homemedia import db, scanner, videos

from .conftest import APP_HEADERS, AUTH_PAIR, login, make_track
from .test_app_api import HEAT


def _can_write(db_path) -> bool:
    """Whether another connection can write right now (i.e. nobody holds the lock)."""
    other = sqlite3.connect(db_path, timeout=0.2, isolation_level=None)
    try:
        other.execute("BEGIN IMMEDIATE")   # really asks for the write lock, every time
        other.execute("ROLLBACK")
        return True
    except sqlite3.OperationalError:
        return False
    finally:
        other.close()


def test_waiting_save_does_not_freeze_other_requests(vclient, monkeypatch):
    from homemedia import auth
    c = vclient
    login(c, "member")
    ticket = c.get(f"/api/play/{HEAT}").json()["ticket"]
    reached = threading.Event()
    real_ok = auth.ticket_ok

    def ticket_ok(*args):                          # runs just before the save writes
        reached.set()
        return real_ok(*args)

    monkeypatch.setattr(auth, "ticket_ok", ticket_ok)
    lock = sqlite3.connect(c.cfg.db_path, timeout=30)
    result = {}

    def save():
        r = c.post("/api/progress", json={"id": HEAT, "seconds": 5, "duration": 100, "ticket": ticket},
                   headers=APP_HEADERS)
        result["save"] = r.status_code

    t = threading.Thread(target=save)
    try:
        lock.execute("BEGIN IMMEDIATE")            # something else is writing (e.g. a scan)
        t.start()
        assert reached.wait(5)                     # the save is now at its write, waiting for the lock
        start = time.perf_counter()
        assert c.get("/api/profiles").status_code == 200
        assert time.perf_counter() - start < 1.0   # other requests still answer straight away
        assert "save" not in result                # (the save really was still waiting)
    finally:
        lock.rollback()
        t.join(10)
    assert result["save"] == 200                   # and the save goes through once the lock is free


def test_video_scan_holds_no_lock_while_probing(vclient, monkeypatch):
    c = vclient
    seen = []
    real = videos.media_info

    def probing(path):
        seen.append(_can_write(c.cfg.db_path))
        return real(path)

    monkeypatch.setattr(videos, "media_info", probing)
    root = c.cfg.videos_dir
    for name in ("New One (2001).mp4", "New Two (2002).mp4"):
        (root / "Movies" / name).write_bytes((root / "Movies/Toy Story (1995).mp4").read_bytes())
    c.app.state.video_scanner.scan()
    assert seen == [True, True]
    n = sqlite3.connect(c.cfg.db_path).execute("SELECT COUNT(*) FROM videos WHERE title LIKE 'New%'").fetchone()[0]
    assert n == 2


def test_music_scan_holds_no_lock_while_reading_tags(tmp_path, monkeypatch):
    import shutil
    if not shutil.which("ffmpeg"):
        import pytest
        pytest.skip("ffmpeg needed")
    music = tmp_path / "music"
    for i in range(3):
        make_track(music / "A" / "B" / f"{i}.mp3", f"S{i}", "A", "B", i + 1)
    path = tmp_path / "db.sqlite"
    db.init(path)
    seen = []
    real = scanner.read_song

    def reading(root, p):
        seen.append(_can_write(path))
        return real(root, p)

    monkeypatch.setattr(scanner, "read_song", reading)
    monkeypatch.setattr(scanner, "BATCH", 2)       # also exercise a mid-scan batch save
    scanner.Scanner(music, path).scan()
    assert seen == [True, True, True]
    assert sqlite3.connect(path).execute("SELECT COUNT(*) FROM songs").fetchone()[0] == 3


def test_slow_drive_in_video_share_does_not_freeze_others(vclient, monkeypatch):
    c = vclient
    real = Path.iterdir
    entered, release = threading.Event(), threading.Event()

    def slow_iterdir(self):
        if self.name == "Movies":
            entered.set()
            release.wait(5)                        # a sleeping USB drive waking up
        return real(self)

    monkeypatch.setattr(Path, "iterdir", slow_iterdir)
    t = threading.Thread(target=lambda: c.request("PROPFIND", "/dav/Movies/", headers={"Depth": "1"},
                                                  auth=AUTH_PAIR))
    try:
        t.start()
        assert entered.wait(5)                     # the share request is now stuck on the drive
        start = time.perf_counter()
        assert c.get("/api/profiles").status_code == 200
        assert time.perf_counter() - start < 1.0
    finally:
        release.set()
        t.join(10)
