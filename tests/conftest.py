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


# ---------------------------------------------------------------- video app fixtures

APP_HEADERS = {"X-Requested-With": "homemedia"}
ADMIN_PASSWORD = "admin password 1"


def _png(width=400, height=600, color=(200, 40, 40), mode="RGB") -> bytes:
    import io

    from PIL import Image
    buf = io.BytesIO()
    Image.new(mode, (width, height), color).save(buf, "PNG")
    return buf.getvalue()


class FakeTMDB:
    """Stands in for TMDB in tests, with made-up placeholder data (no real key, no network)."""

    def __init__(self):
        self.calls = []
        self.fail = False

    def get(self, path, **params):
        from homemedia.tmdb import TMDBError
        self.calls.append((path, params))
        if self.fail:
            raise TMDBError("TMDB answered 503")
        q = params.get("query", "")
        if path == "/search/movie":
            ids = {"Heat": 1001, "Toy Story": 1002}
            return {"results": [{"id": ids[q]}] if q in ids else []}
        if path == "/search/tv":
            return {"results": [{"id": 2001}] if q == "My Show" else []}
        if path == "/movie/1001":
            return {
                "title": "Heat", "release_date": "1995-12-15", "runtime": 170, "overview": "A placeholder heist.",
                "genres": [{"name": "Crime"}, {"name": "Drama"}], "imdb_id": "tt0000001",
                "credits": {"crew": [{"id": 5, "name": "Test Director", "job": "Director"}],
                            "cast": [{"id": 6, "name": "Actor One"}, {"id": 7, "name": "Actor Two"}]},
                "release_dates": {"results": [{"iso_3166_1": "US", "release_dates": [{"certification": "R"}]}]},
                "poster_path": "/heat.jpg", "backdrop_path": "/heat-bd.jpg",
                "images": {"logos": [{"iso_639_1": "fr", "file_path": "/fr.png"},
                                     {"iso_639_1": "en", "file_path": "/heat-logo.png"}]},
            }
        if path == "/movie/1002":
            return {
                "title": "Toy Story", "release_date": "1995-11-22", "runtime": 81, "overview": "Placeholder toys.",
                "genres": [{"name": "Family"}, {"name": "Comedy"}], "imdb_id": "tt0000002",
                "credits": {"crew": [], "cast": []},
                "release_dates": {"results": [{"iso_3166_1": "US", "release_dates": [{"certification": "G"}]}]},
                "poster_path": "/toy.jpg", "backdrop_path": None, "images": {"logos": []},
            }
        if path == "/tv/2001":
            return {
                "name": "My Show", "first_air_date": "2020-01-01", "overview": "A placeholder show.",
                "genres": [{"name": "Family"}], "external_ids": {"imdb_id": "tt0000003"},
                "credits": {"crew": [], "cast": [{"id": 8, "name": "Host"}]},
                "content_ratings": {"results": [{"iso_3166_1": "US", "rating": "TV-G"}]},
                "poster_path": "/show.jpg", "backdrop_path": "/show-bd.jpg", "images": {"logos": []},
            }
        if path == "/tv/2001/season/1":
            return {"episodes": [{"episode_number": 1, "name": "Pilot", "runtime": 1, "still_path": "/ep1.jpg"},
                                 {"episode_number": 2, "name": "Beach Day", "runtime": 1}]}
        raise TMDBError("TMDB answered 404")

    def image(self, path):
        self.calls.append(("image", path))
        if path.endswith("logo.png"):
            return _png(800, 200, (255, 255, 255, 0), "RGBA")
        return _png(1000, 1500, (30, 90, 200))


@pytest.fixture(scope="session")
def sample_mp4(tmp_path_factory):
    """A tiny real video the iPhone could play (H.264 + AAC in MP4)."""
    if not shutil.which("ffmpeg"):
        pytest.skip("ffmpeg needed to build test files")
    d = tmp_path_factory.mktemp("samples")
    mp4, mkv = d / "sample.mp4", d / "sample.mkv"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10",
                    "-f", "lavfi", "-i", "sine=frequency=440", "-t", "4", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", "-c:a", "aac", "-movflags", "+faststart", str(mp4)], check=True)
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(mp4), "-c", "copy", str(mkv)], check=True)
    return mp4, mkv


def make_videos(root: Path, sample_mp4):
    mp4, mkv = sample_mp4
    files = {
        "Movies/Heat (1995)/Heat (1995).mp4": mp4,
        "Movies/Toy Story (1995).mp4": mp4,
        "Movies/Old Film (1950).mkv": mkv,
        "TV Shows/My Show/Season 01/My Show - S01E01.mp4": mp4,
        "TV Shows/My Show/Season 01/My Show - S01E02.mp4": mp4,
    }
    for rel, src in files.items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copy(src, root / rel)


def _app_client(tmp_path, sample_mp4, tmdb_client, web_dir=None):
    from homemedia import auth, db
    music = tmp_path / "music"
    music.mkdir()
    videos = tmp_path / "videos"
    make_videos(videos, sample_mp4)
    cfg = Config(music_dir=music, videos_dir=videos, data_dir=tmp_path / "data", username=USER, password=PASSWORD,
                 scan_interval_minutes=0, tmdb_api_key="placeholder-not-a-real-key" if tmdb_client else "")
    cfg.data_dir.mkdir()
    cfg.cache_dir.mkdir()
    app = create_app(cfg, tmdb_client=tmdb_client, web_dir=web_dir or tmp_path / "no-web")
    conn = db.connect(cfg.db_path)
    ids = {
        "admin": auth.create_profile(conn, "You", "admin", password=ADMIN_PASSWORD),
        "member": auth.create_profile(conn, "Sam", "member", password="member password"),
        "kids": auth.create_profile(conn, "Kids", "kids"),
    }
    auth.set_household_pin(conn, "1234")
    conn.close()
    with TestClient(app) as c:
        app.state.video_scanner.lock.acquire()  # wait for the startup scan
        app.state.video_scanner.lock.release()
        app.state.video_scanner.scan()          # and run one (with TMDB lookups) to be sure
        app.state.metadata.lock.acquire()       # and let any startup TMDB lookup finish
        app.state.metadata.lock.release()
        app.state.metadata.refresh()
        c.cfg, c.app, c.ids, c.tmdb = cfg, app, ids, tmdb_client
        yield c


@pytest.fixture
def vclient(tmp_path, sample_mp4):
    yield from _app_client(tmp_path, sample_mp4, FakeTMDB())


@pytest.fixture
def vclient_no_tmdb(tmp_path, sample_mp4):
    yield from _app_client(tmp_path, sample_mp4, None)


def login(c, who="admin", **secret):
    from homemedia.auth import SESSION_COOKIE
    if not secret:
        secret = {"admin": {"password": ADMIN_PASSWORD}, "member": {"password": "member password"},
                  "kids": {}}[who]
    c.cookies.clear()
    r = c.post("/api/login", json={"profile": c.ids[who], **secret}, headers=APP_HEADERS)
    assert r.status_code == 200, r.text
    assert c.cookies.get(SESSION_COOKIE)
    return r
AUTH_PAIR = (USER, PASSWORD)
