import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from homemedia.config import Config
from homemedia.main import create_app

USER, PASSWORD = "me", "secret pass"


def make_track(path: Path, title, artist, album, track, album_artist=None, cover: Path | None = None):
    path.parent.mkdir(parents=True, exist_ok=True)
    cmd = ["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "sine=frequency=440:duration=2"]
    if cover:
        cmd += ["-i", str(cover), "-map", "0:a", "-map", "1:v", "-c:v", "copy", "-disposition:v", "attached_pic"]
    meta = {"title": title, "artist": artist, "album": album, "track": str(track),
            "date": "2001", "genre": "Rock"}
    if album_artist:
        meta["album_artist"] = album_artist
    for k, v in meta.items():
        cmd += ["-metadata", f"{k}={v}"]
    cmd.append(str(path))
    subprocess.run(cmd, check=True)


@pytest.fixture
def library(tmp_path):
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg needed to build test files")
    music = tmp_path / "music"
    cover = tmp_path / "cover.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=red:s=300x300",
                    "-frames:v", "1", str(cover)], check=True)
    make_track(music / "The Band" / "First" / "01.mp3", "Song A", "The Band", "First", 1, cover=cover)
    make_track(music / "The Band" / "First" / "02.mp3", "Song B", "The Band", "First", 2)
    make_track(music / "Zed" / "Second" / "01.flac", "Song C", "Zed feat. X", "Second", 1, album_artist="Zed")
    shutil.copy(cover, music / "Zed" / "Second" / "folder.png")
    return music


@pytest.fixture
def client(tmp_path, library):
    cfg = Config(music_dir=library, videos_dir=tmp_path / "videos", data_dir=tmp_path / "data", username=USER, password=PASSWORD,
                 scan_interval_minutes=0)
    cfg.data_dir.mkdir()
    cfg.cache_dir.mkdir()
    app = create_app(cfg)
    app.state.scanner.scan()
    with TestClient(app) as c:
        app.state.scanner.lock.acquire()  # wait for startup scan
        app.state.scanner.lock.release()
        c.cfg = cfg
        c.app = app
        c.scanner = app.state.scanner
        yield c


def api(client, method, **params):
    salt = "abc123"
    token = hashlib.md5((PASSWORD + salt).encode()).hexdigest()
    q = {"u": USER, "t": token, "s": salt, "v": "1.16.1", "c": "test", "f": "json", **params}
    r = client.get(f"/rest/{method}.view", params=q)
    assert r.status_code == 200
    if "json" in r.headers["content-type"]:
        return r.json()["subsonic-response"]
    return r
