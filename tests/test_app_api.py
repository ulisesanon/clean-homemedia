"""TMDB details and artwork, Home/Library/title pages, kids filtering and playback."""

import io
import time
import subprocess
import sqlite3
import urllib.error
import urllib.request

import pytest
from PIL import Image

from homemedia import tmdb
from homemedia.videos import media_info, show_id, video_id

from .conftest import APP_HEADERS, login

H = APP_HEADERS
HEAT = video_id("Movies/Heat (1995)/Heat (1995).mp4")
TOY = video_id("Movies/Toy Story (1995).mp4")
OLD = video_id("Movies/Old Film (1950).mkv")
SHOW = show_id("My Show")
EP1 = video_id("TV Shows/My Show/Season 01/My Show - S01E01.mp4")
EP2 = video_id("TV Shows/My Show/Season 01/My Show - S01E02.mp4")


# ---------------------------------------------------------------- TMDB details

def test_title_details_from_tmdb(vclient):
    login(vclient)
    d = vclient.get(f"/api/titles/{HEAT}").json()
    assert d["kind"] == "movie" and d["title"] == "Heat" and d["year"] == 1995
    assert d["runtime"] == 170 * 60 and d["rating"] == "adult" and d["genres"] == ["Crime", "Drama"]
    assert d["overview"] == "A placeholder heist." and d["imdb_id"] == "tt0000001" and d["tmdb_id"] == 1001
    assert d["directors"] == [{"name": "Test Director", "person": "pe5"}]
    assert d["cast"][0] == {"name": "Actor One", "person": "pe6"}
    assert d["art"] == {"backdrop": f"/api/art/{HEAT}/backdrop?w=1280", "logo": f"/api/art/{HEAT}/logo?w=600",
                        "poster": f"/api/art/{HEAT}/poster?w=342"}
    # Colours come from the (blue) placeholder poster.
    assert set(d["colors"]) == {"bg", "fg", "tint"}
    r, g, b = (int(d["colors"]["bg"][i:i + 2], 16) for i in (1, 3, 5))
    assert b > r and b > g
    assert d["in_my_list"] is False and d["watched"] is False
    assert d["progress"] == {"seconds": 0, "duration": 170 * 60}


def test_missing_artwork_and_unmatched_titles(vclient):
    login(vclient)
    toy = vclient.get(f"/api/titles/{TOY}").json()
    assert toy["art"]["backdrop"] is None and toy["art"]["logo"] is None and toy["art"]["poster"]
    old = vclient.get(f"/api/titles/{OLD}").json()  # TMDB doesn't know it
    assert old["title"] == "Old Film" and old["year"] == 1950 and old["rating"] is None
    assert old["art"] == {"backdrop": None, "logo": None, "poster": None}
    assert old["colors"]["bg"].startswith("#") and old["runtime"] == 4  # from the file itself


def test_lookups_are_not_repeated(vclient):
    n = len(vclient.tmdb.calls)
    vclient.app.state.video_scanner.scan()
    assert len(vclient.tmdb.calls) == n


def test_works_without_tmdb_key(vclient_no_tmdb):
    c = vclient_no_tmdb
    login(c)
    d = c.get(f"/api/titles/{HEAT}").json()
    assert d["title"] == "Heat" and d["art"]["poster"] is None and d["colors"]["bg"]
    assert c.get("/api/home").json()["featured"]["id"]
    assert c.get(f"/api/art/{HEAT}/poster").status_code == 404


def test_tmdb_trouble_is_retried_later(vclient):
    c = vclient
    conn = sqlite3.connect(c.cfg.db_path)
    conn.execute("DELETE FROM metadata")
    conn.commit()
    c.tmdb.fail = True
    c.app.state.metadata.refresh()
    statuses = {r[0] for r in conn.execute("SELECT status FROM metadata")}
    assert statuses == {"error"}
    c.tmdb.fail = False
    conn.execute("UPDATE metadata SET fetched = fetched - 7200")
    conn.commit()
    c.app.state.metadata.refresh()
    assert conn.execute("SELECT status FROM metadata WHERE item_id = ?", (HEAT,)).fetchone()[0] == "ok"


def test_tmdb_key_never_appears_in_errors(monkeypatch):
    key = "SUPERSECRETKEY123"

    def boom(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 401, "Unauthorized", {}, None)

    monkeypatch.setattr(urllib.request, "urlopen", boom)
    client = tmdb.TMDB(key)
    with pytest.raises(tmdb.TMDBError) as e:
        client.get("/search/movie", query="Heat")
    assert key not in str(e.value) and key not in repr(e.value.__cause__) and "401" in str(e.value)
    # A v4 token goes in a header, not the address.
    seen = {}

    def capture(req, timeout):
        seen["url"], seen["auth"] = req.full_url, req.headers.get("Authorization")
        raise urllib.error.URLError("offline")

    monkeypatch.setattr(urllib.request, "urlopen", capture)
    with pytest.raises(tmdb.TMDBError):
        tmdb.TMDB("eyJhbGciOiJIUzI1NiJ9.token").get("/movie/1")
    assert "eyJ" not in seen["url"] and seen["auth"].startswith("Bearer ")


def test_config_hides_secrets(tmp_path):
    from homemedia import config
    conf = tmp_path / "c.toml"
    conf.write_text(f'music_dir = "{tmp_path}"\ndata_dir = "{tmp_path}/d"\nusername = "u"\npassword = "pw-XYZZY"\n'
                    'tmdb_api_key = " k-PLUGH "\nbackup_copy_dir = "/mnt/x/backups"\n')
    cfg = config.load(str(conf))
    assert cfg.tmdb_api_key == "k-PLUGH" and str(cfg.backup_copy_dir) == "/mnt/x/backups"
    assert "XYZZY" not in repr(cfg) and "PLUGH" not in repr(cfg)


def test_ratings_and_colours():
    assert tmdb.RATINGS["PG"] == "family" and tmdb.RATINGS["PG-13"] == "teen" and tmdb.RATINGS["TV-MA"] == "adult"
    light, dark = tmdb.colors_from_rgb((250, 230, 120)), tmdb.colors_from_rgb((20, 30, 60))
    assert light["fg"] == "#1B1608" and dark["fg"] == "#F3F1EC"
    assert tmdb.colors_for_title("Metropolis") == tmdb.colors_for_title("metropolis")


# ---------------------------------------------------------------- artwork

def test_artwork_is_cached_and_resized(vclient):
    login(vclient)
    r = vclient.get(f"/api/art/{HEAT}/poster?w=300")
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert Image.open(io.BytesIO(r.content)).width == 342   # snapped to a standard size
    logo = vclient.get(f"/api/art/{HEAT}/logo?w=600")
    assert logo.headers["content-type"] == "image/png"
    assert Image.open(io.BytesIO(logo.content)).mode == "RGBA"  # keeps transparency
    downloads = [c for c in vclient.tmdb.calls if c[0] == "image"]
    vclient.get(f"/api/art/{HEAT}/poster?w=300")
    assert [c for c in vclient.tmdb.calls if c[0] == "image"] == downloads  # served from the cache
    assert vclient.get(f"/api/art/{EP1}/still?w=640").status_code == 200
    assert vclient.get(f"/api/art/{EP2}/still").status_code == 404     # TMDB has no still
    assert vclient.get(f"/api/art/{TOY}/backdrop").status_code == 404
    assert vclient.get(f"/api/art/{HEAT}/banner").status_code == 404
    vclient.cookies.clear()
    assert vclient.get(f"/api/art/{HEAT}/poster").status_code == 401


# ---------------------------------------------------------------- browsing

def test_home(vclient):
    login(vclient)
    home = vclient.get("/api/home").json()
    assert home["featured"]["art"]["backdrop"] and home["featured"]["colors"]["bg"]
    keys = [r["key"] for r in home["rows"]]
    assert keys == ["recent", "shows"]  # empty rows are left out
    recent = home["rows"][0]["items"]
    assert {i["id"] for i in recent} == {HEAT, TOY, OLD, SHOW}
    show = next(i for i in recent if i["id"] == SHOW)
    assert show["kind"] == "show" and show["art"]["poster"] == f"/api/art/{SHOW}/poster?w=342"
    assert home["rows"][1]["items"][0]["id"] == SHOW
    assert home["genres"] == ["Comedy", "Crime", "Drama", "Family"]


def test_library_filters_and_pages(vclient):
    login(vclient)
    lib = lambda **q: vclient.get("/api/library", params=q).json()
    assert lib()["total"] == 4
    assert {i["id"] for i in lib(type="movie")["items"]} == {HEAT, TOY, OLD}
    assert [i["id"] for i in lib(type="show")["items"]] == [SHOW]
    assert {i["id"] for i in lib(genre="family")["items"]} == {TOY, SHOW}
    assert [i["title"] for i in lib(sort="title")["items"]] == ["Heat", "My Show", "Old Film", "Toy Story"]
    assert [i["year"] for i in lib(sort="year")["items"]][0] == 2020
    page = lib(sort="title", offset=1, limit=2)
    assert page["total"] == 4 and [i["title"] for i in page["items"]] == ["My Show", "Old Film"]
    assert vclient.get("/api/library", params={"type": "music"}).status_code == 400
    assert vclient.get("/api/library", params={"limit": "lots"}).json()["error"]["code"] == "bad_request"


def test_show_details(vclient):
    login(vclient)
    d = vclient.get(f"/api/titles/{SHOW}").json()
    assert d["kind"] == "show" and d["rating"] == "family" and d["imdb_id"] == "tt0000003"
    eps = d["seasons"][0]["episodes"]
    assert d["seasons"][0]["number"] == 1 and [e["title"] for e in eps] == ["Pilot", "Beach Day"]
    assert eps[0]["still"] == f"/api/art/{EP1}/still?w=640" and eps[1]["still"] is None
    assert eps[0]["runtime"] == 60 and d["next_up"] == EP1
    assert vclient.get("/api/titles/vinope").status_code == 404


def test_kids_only_see_family_titles(vclient):
    login(vclient, "kids")
    assert {i["id"] for i in vclient.get("/api/library").json()["items"]} == {TOY, SHOW}
    home = vclient.get("/api/home").json()
    assert {i["id"] for r in home["rows"] for i in r["items"]} == {TOY, SHOW}
    assert "Crime" not in home["genres"]
    for path in (f"/api/titles/{HEAT}", f"/api/titles/{OLD}", f"/api/play/{HEAT}", f"/api/stream/{HEAT}",
                 f"/api/art/{HEAT}/poster"):
        assert vclient.get(path).status_code == 404, path
    assert vclient.put(f"/api/my-list/{HEAT}", headers=H).status_code == 404
    assert vclient.get(f"/api/play/{TOY}").status_code == 200


# ---------------------------------------------------------------- lists and watched

def test_my_list_and_watched(vclient):
    login(vclient, "member")
    assert vclient.put(f"/api/my-list/{HEAT}", headers=H).status_code == 204
    assert vclient.put(f"/api/my-list/{HEAT}", headers=H).status_code == 204  # twice is fine
    assert vclient.get(f"/api/titles/{HEAT}").json()["in_my_list"] is True
    rows = {r["key"]: r for r in vclient.get("/api/home").json()["rows"]}
    assert [i["id"] for i in rows["my_list"]["items"]] == [HEAT]
    login(vclient, "admin")  # lists are per profile
    assert "my_list" not in {r["key"] for r in vclient.get("/api/home").json()["rows"]}
    login(vclient, "member")
    assert vclient.delete(f"/api/my-list/{HEAT}", headers=H).status_code == 204
    assert vclient.get(f"/api/titles/{HEAT}").json()["in_my_list"] is False

    assert vclient.put(f"/api/watched/{SHOW}", headers=H).status_code == 204
    d = vclient.get(f"/api/titles/{SHOW}").json()
    assert d["watched"] is True and all(e["watched"] for e in d["seasons"][0]["episodes"])
    assert vclient.delete(f"/api/watched/{EP2}", headers=H).status_code == 204
    d = vclient.get(f"/api/titles/{SHOW}").json()
    assert d["watched"] is False and d["next_up"] == EP2
    assert vclient.put("/api/watched/vinope", headers=H).status_code == 404


# ---------------------------------------------------------------- playback

def save(c, vid, seconds, duration):
    """Save progress the way the app does: with the ticket from /api/play."""
    ticket = c.get(f"/api/play/{vid}").json()["ticket"]
    return c.post("/api/progress", json={"id": vid, "seconds": seconds, "duration": duration, "ticket": ticket},
                  headers=H)

def test_play_and_seek(vclient):
    login(vclient, "member")
    p = vclient.get(f"/api/play/{HEAT}").json()
    ticket = p.pop("ticket")
    tracks = p.pop("audio_tracks")
    assert p == {"url": f"/api/stream/{HEAT}", "type": "video/mp4", "start_at": 0, "captions": [], "next": None,
                 "queue": []}
    assert [t["detail"] for t in tracks] == ["AAC 1.0"]
    assert isinstance(ticket, str) and ticket
    full = vclient.get(p["url"])
    assert full.status_code == 200 and full.headers["accept-ranges"] == "bytes"
    size = len(full.content)
    part = vclient.get(p["url"], headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and part.content == full.content[100:200]
    assert part.headers["content-range"] == f"bytes 100-199/{size}"
    assert vclient.head(p["url"]).headers["content-length"] == str(size)
    vclient.cookies.clear()
    assert vclient.get(p["url"]).status_code == 401


def test_files_that_need_converting(vclient):
    login(vclient)
    r = vclient.get(f"/api/play/{OLD}")
    assert r.status_code == 409 and r.json()["error"]["code"] == "needs_preparing"
    assert vclient.get(f"/api/stream/{OLD}").status_code == 404


def test_missing_file(vclient):
    login(vclient)
    (vclient.cfg.videos_dir / "Movies/Toy Story (1995).mp4").unlink()
    r = vclient.get(f"/api/play/{TOY}")
    assert r.status_code == 404 and r.json()["error"]["code"] == "missing_file"


def test_episode_play_has_next(vclient):
    login(vclient)
    assert vclient.get(f"/api/play/{EP1}").json()["next"] == {"id": EP2, "title": "S1 E2 · Beach Day"}
    assert vclient.get(f"/api/play/{EP2}").json()["next"] is None


def test_progress_continue_watching_and_watched(vclient):
    login(vclient, "member")
    r = save(vclient, HEAT, 3600, 10200)
    assert r.status_code == 200 and r.json()["watched"] is False and r.json()["ticket"]
    assert vclient.get(f"/api/play/{HEAT}").json()["start_at"] == 3600
    rows = {r["key"]: r for r in vclient.get("/api/home").json()["rows"]}
    item = rows["continue"]["items"][0]
    assert item["id"] == HEAT and item["art"]["still"] == f"/api/art/{HEAT}/backdrop?w=640"
    assert item["progress"] == {"seconds": 3600, "duration": 10200, "label": "1h 50m left"}
    assert vclient.get(f"/api/titles/{HEAT}").json()["progress"]["seconds"] == 3600

    save(vclient, EP1, 30, 60)
    items = {r["key"]: r for r in vclient.get("/api/home").json()["rows"]}["continue"]["items"]
    assert items[0]["id"] == EP1 and items[0]["kind"] == "episode" and items[0]["episode"] == "S1 E1 · Pilot"
    assert items[0]["progress"]["label"] == "1 min left"
    assert vclient.get(f"/api/titles/{SHOW}").json()["next_up"] == EP1

    # Removing from Continue watching.
    assert vclient.delete(f"/api/continue/{EP1}", headers=H).status_code == 204
    items = {r["key"]: r for r in vclient.get("/api/home").json()["rows"]}["continue"]["items"]
    assert [i["id"] for i in items] == [HEAT]

    # 95% counts as watched.
    r = save(vclient, HEAT, 9700, 10200)
    assert r.json()["watched"] is True
    assert "continue" not in {r["key"] for r in vclient.get("/api/home").json()["rows"]}
    d = vclient.get(f"/api/titles/{HEAT}").json()
    assert d["watched"] is True and vclient.get(f"/api/play/{HEAT}").json()["start_at"] == 0

    bad = [{"id": HEAT, "seconds": -1}, {"id": HEAT, "seconds": "10"}, {"id": HEAT, "seconds": 5, "duration": 0}]
    for body in bad:
        assert vclient.post("/api/progress", json=body, headers=H).status_code == 400
    assert vclient.post("/api/progress", json={"id": "vinope", "seconds": 1}, headers=H).status_code == 404
    assert vclient.post("/api/progress", content="not json", headers=H).status_code == 400


def test_progress_is_per_profile(vclient):
    login(vclient, "member")
    save(vclient, HEAT, 100, 1000)
    login(vclient, "admin")
    assert vclient.get(f"/api/play/{HEAT}").json()["start_at"] == 0


def test_media_info(sample_mp4, monkeypatch):
    mp4, mkv = sample_mp4
    info = media_info(mp4)
    assert info["playable"] == 1 and info["vcodec"] == "h264" and info["acodec"] == "aac"
    assert 3.5 < info["duration"] < 4.5
    assert media_info(mkv)["playable"] == 0

    def fake(tag, audio="aac", codec="hevc", pix="yuv420p"):
        return lambda path: {"format": {"format_name": "mov,mp4,m4a,3gp,3g2,mj2", "duration": "10"},
                             "streams": [{"codec_type": "video", "codec_name": codec, "codec_tag_string": tag,
                                          "pix_fmt": pix},
                                         {"codec_type": "audio", "codec_name": audio}]}
    from homemedia import videos
    monkeypatch.setattr(videos, "probe", fake("hvc1"))
    assert media_info(mp4)["playable"] == 1
    monkeypatch.setattr(videos, "probe", fake("hvc1", pix="yuv420p10le"))  # 10-bit HEVC plays
    assert media_info(mp4)["playable"] == 1
    monkeypatch.setattr(videos, "probe", fake("hvc1", pix="yuv422p10le"))  # 4:2:2 HEVC doesn't
    assert media_info(mp4)["playable"] == 0
    monkeypatch.setattr(videos, "probe", fake("hev1"))   # Safari can't play this tag
    assert media_info(mp4)["playable"] == 0
    for audio in ("dts", "truehd", "opus", "flac"):
        monkeypatch.setattr(videos, "probe", fake("hvc1", audio))
        assert media_info(mp4)["playable"] == 0, audio
    for audio in ("ac3", "eac3", "mp3", "alac"):
        monkeypatch.setattr(videos, "probe", fake("hvc1", audio))
        assert media_info(mp4)["playable"] == 1, audio
    monkeypatch.setattr(videos, "probe", fake("avc1", codec="h264", pix=None))  # unknown format: be safe
    assert media_info(mp4)["playable"] == 0
    monkeypatch.setattr(videos, "probe", lambda path: {})  # ffprobe failed: unknown, retried next scan
    assert media_info(mp4)["playable"] is None


@pytest.mark.parametrize("pix,profile,playable", [
    ("yuv420p", "high", 1),
    ("yuv420p10le", "high10", 0),   # High 10: iPhones can't decode it
    ("yuv422p", "high422", 0),
    ("yuv444p", "high444", 0),
])
def test_h264_colour_formats(tmp_path, pix, profile, playable):
    f = tmp_path / f"{profile}.mp4"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=160x90:rate=10", "-t", "1",
                    "-c:v", "libx264", "-pix_fmt", pix, "-profile:v", profile, str(f)], check=True)
    assert media_info(f)["playable"] == playable


def test_probe_only_opens_local_files(tmp_path):
    """A "video" that is really a playlist pointing at a web address must not be fetched."""
    from homemedia import videos
    # Newer ffmpeg already refuses playlists disguised with a video extension; older
    # ones (e.g. Ubuntu 22.04's) don't, which is what the whitelist is for. A file
    # named .m3u8 shows the whitelist itself at work on any version.
    playlist = "#EXTM3U\n#EXT-X-MEDIA-SEQUENCE:0\n#EXTINF:10.0,\nhttp://127.0.0.1:9/x.ts\n#EXT-X-ENDLIST\n"
    trap = tmp_path / "trap.m3u8"
    trap.write_text(playlist)
    r = subprocess.run(["ffprobe", "-v", "error", *videos.PROTOCOLS, str(trap)], capture_output=True, text=True)
    assert "not on whitelist" in r.stderr
    disguised = tmp_path / "trap.mp4"
    disguised.write_text(playlist)
    assert not media_info(disguised)["playable"]


def test_old_database_is_upgraded(tmp_path):
    from homemedia import db
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE videos (id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, mtime REAL NOT NULL, "
                 "size INTEGER NOT NULL, kind TEXT NOT NULL, title TEXT, year INTEGER, show TEXT, season INTEGER, "
                 "episode INTEGER, problem TEXT, has_subs INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL)")
    conn.execute("INSERT INTO videos VALUES ('vi1', 'a.mp4', 123, 1, 'movie', 'A', 2000, NULL, NULL, NULL, NULL, 0, 'x')")
    conn.commit()
    conn.close()
    db.init(path)
    conn = sqlite3.connect(path)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(videos)")}
    assert {"duration", "playable", "vcodec"} <= cols
    assert conn.execute("SELECT mtime FROM videos").fetchone()[0] == 0  # re-checked on the next scan


def test_progress_needs_a_ticket_from_the_same_profile(vclient):
    c = vclient
    login(c, "member")
    ticket = c.get(f"/api/play/{HEAT}").json()["ticket"]
    body = {"id": HEAT, "seconds": 100, "duration": 1000}
    for bad in ({}, {"ticket": "nonsense"}, {"ticket": "99999999999.abc"}, {"ticket": 5}):
        r = c.post("/api/progress", json={**body, **bad}, headers=H)
        assert r.status_code == 409 and r.json()["error"]["code"] == "profile_changed", bad
    ep_ticket = c.get(f"/api/play/{EP1}").json()["ticket"]
    assert c.post("/api/progress", json={**body, "ticket": ep_ticket}, headers=H).status_code == 409  # other video
    r = c.post("/api/progress", json={**body, "ticket": ticket}, headers=H)
    assert r.status_code == 200
    renewed = r.json()["ticket"]
    # Someone switches to another profile while the old player is still open:
    login(c, "admin")
    r = c.post("/api/progress", json={**body, "seconds": 500, "ticket": renewed}, headers=H)
    assert r.status_code == 409 and r.json()["error"]["code"] == "profile_changed"
    assert c.get(f"/api/play/{HEAT}").json()["start_at"] == 0          # nothing saved on the admin profile
    login(c, "member")
    assert c.get(f"/api/play/{HEAT}").json()["start_at"] == 100         # member's progress untouched


def test_expired_ticket(vclient, monkeypatch):
    from homemedia import auth
    login(vclient, "member")
    ticket = vclient.get(f"/api/play/{HEAT}").json()["ticket"]
    real = time.time
    monkeypatch.setattr(auth.time, "time", lambda: real() + auth.TICKET_HOURS * 3600 + 60)
    r = vclient.post("/api/progress", json={"id": HEAT, "seconds": 1, "duration": 10, "ticket": ticket}, headers=H)
    assert r.status_code == 409


# ---------------------------------------------------------------- ratings for your own videos

def test_family_folder_and_admin_ratings(vclient):
    c = vclient
    root = c.cfg.videos_dir
    (root / "Family" / "Home Videos").mkdir(parents=True)
    (root / "Family" / "Home Videos" / "Beach Trip (2024).mp4").write_bytes(
        (root / "Movies/Toy Story (1995).mp4").read_bytes())
    c.app.state.video_scanner.scan()
    beach = video_id("Family/Home Videos/Beach Trip (2024).mp4")

    login(c, "kids")
    kids_ids = {i["id"] for i in c.get("/api/library").json()["items"]}
    assert beach in kids_ids and OLD not in kids_ids                  # Family folder: visible to kids

    login(c, "admin")
    d = c.get(f"/api/titles/{beach}").json()
    assert d["rating"] == "family" and d["rating_source"] == "folder"
    assert c.get(f"/api/titles/{HEAT}").json()["rating_source"] == "tmdb"
    assert c.get(f"/api/titles/{OLD}").json()["rating_source"] is None

    # The admin rates the unrated old film as family, and hides the beach video.
    r = c.put(f"/api/admin/titles/{OLD}/rating", json={"rating": "family"}, headers=H)
    assert r.json() == {"id": OLD, "rating": "family", "rating_source": "admin"}
    assert c.put(f"/api/admin/titles/{beach}/rating", json={"rating": None}, headers=H).status_code == 200
    assert c.put(f"/api/admin/titles/{SHOW}/rating", json={"rating": "teen"}, headers=H).status_code == 200
    login(c, "kids")
    kids_ids = {i["id"] for i in c.get("/api/library").json()["items"]}
    assert OLD in kids_ids and beach not in kids_ids and SHOW not in kids_ids  # admin beats folder and TMDB

    login(c, "admin")
    r = c.delete(f"/api/admin/titles/{beach}/rating", headers=H)        # back to automatic
    assert r.json() == {"id": beach, "rating": "family", "rating_source": "folder"}

    bad = [({"rating": "pg"}, 400), ({}, 400)]
    for body, code in bad:
        assert c.put(f"/api/admin/titles/{OLD}/rating", json=body, headers=H).status_code == code
    assert c.put(f"/api/admin/titles/{EP1}/rating", json={"rating": "family"}, headers=H).status_code == 400
    assert c.put("/api/admin/titles/vinope/rating", json={"rating": "family"}, headers=H).status_code == 404
    login(c, "member")
    assert c.put(f"/api/admin/titles/{OLD}/rating", json={"rating": "adult"}, headers=H).status_code == 403
    assert "rating_source" not in c.get(f"/api/titles/{HEAT}").json()  # only admins see where it came from


def test_family_folder_rule():
    from homemedia.library import in_family_folder
    assert in_family_folder("Family/Beach.mp4") and in_family_folder("Movies/family/Up (2009).mp4")
    assert not in_family_folder("Movies/Family Guy (1999).mp4")        # a folder named exactly "Family"
    assert not in_family_folder("Family.mp4")


def test_failed_probe_is_retried(vclient, monkeypatch):
    from homemedia import videos
    c = vclient
    root = c.cfg.videos_dir
    (root / "Movies" / "Late Copy (2003).mp4").write_bytes((root / "Movies/Toy Story (1995).mp4").read_bytes())
    real = videos.probe
    monkeypatch.setattr(videos, "probe", lambda path: {})     # e.g. timed out while still copying
    c.app.state.video_scanner.scan()
    vid = video_id("Movies/Late Copy (2003).mp4")
    row = lambda: sqlite3.connect(c.cfg.db_path).execute("SELECT playable FROM videos WHERE id = ?", (vid,)).fetchone()
    assert row()[0] is None
    login(c)
    assert c.get(f"/api/play/{vid}").status_code == 409        # not playable while unknown
    monkeypatch.setattr(videos, "probe", real)
    c.app.state.video_scanner.scan()                           # unchanged file, but checked again
    assert row()[0] == 1
    calls = []
    monkeypatch.setattr(videos, "probe", lambda path: calls.append(path) or real(path))
    c.app.state.video_scanner.scan()
    assert calls == []                                         # a successful result is kept


def test_key_added_later_looks_titles_up_at_once(vclient_no_tmdb):
    from .conftest import FakeTMDB
    c = vclient_no_tmdb
    assert sqlite3.connect(c.cfg.db_path).execute("SELECT COUNT(*) FROM metadata").fetchone()[0] == 0
    c.app.state.metadata.client = FakeTMDB()                  # the owner adds a key and restarts
    c.app.state.metadata.refresh()
    login(c)
    assert c.get(f"/api/titles/{HEAT}").json()["overview"] == "A placeholder heist."


def test_one_bad_title_does_not_stop_the_rest(vclient):
    c = vclient
    conn = sqlite3.connect(c.cfg.db_path)
    conn.execute("DELETE FROM metadata")
    conn.commit()
    real = c.tmdb.get

    def flaky(path, **params):
        if path == "/movie/1001":
            raise KeyError("unexpected answer")
        return real(path, **params)

    c.tmdb.get = flaky
    c.app.state.metadata.refresh()
    statuses = dict(conn.execute("SELECT item_id, status FROM metadata"))
    assert statuses[HEAT] == "error" and statuses[TOY] == "ok" and statuses[SHOW] == "ok"


def test_ticket_with_odd_characters_is_refused(vclient):
    login(vclient, "member")
    for ticket in ("\u00b2.x", "9999999999.\u00e9", "9999999999." + "g" * 32, "1" * 30 + "." + "a" * 32):
        r = vclient.post("/api/progress", json={"id": HEAT, "seconds": 1, "duration": 10, "ticket": ticket},
                         headers=H)
        assert r.status_code == 409, ticket


def test_artwork_is_rechecked_with_the_server(vclient):
    login(vclient)
    r = vclient.get(f"/api/art/{HEAT}/poster")
    assert "no-cache" in r.headers["cache-control"] and "max-age=604800" not in r.headers["cache-control"]


# ---------------------------------------------------------------- technical details, filters, home hub

def _hdr_two_audio(path):
    """A real 1920x800 (widescreen) HDR10-tagged HEVC file with English 5.1 + Spanish stereo audio."""
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "testsrc=size=1920x800:rate=5",
                    "-f", "lavfi", "-i", "sine=frequency=440", "-f", "lavfi", "-i", "sine=frequency=660",
                    "-t", "1", "-map", "0:v", "-map", "1:a", "-map", "2:a",
                    "-c:v", "libx265", "-preset", "ultrafast", "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1",
                    "-color_primaries", "bt2020", "-color_trc", "smpte2084", "-colorspace", "bt2020nc",
                    "-c:a", "aac", "-ac:a:0", "6", "-ac:a:1", "2",
                    "-metadata:s:a:0", "language=eng", "-metadata:s:a:1", "language=spa",
                    "-metadata:s:a:1", "handler_name=Commentary", "-disposition:a:0", "default",
                    "-disposition:a:1", "0", str(path)], check=True, capture_output=True)


def test_technical_details_and_audio_tracks(vclient):
    c = vclient
    root = c.cfg.videos_dir
    _hdr_two_audio(root / "Movies" / "Wide Film (2021).mp4")
    c.app.state.video_scanner.scan()
    vid = video_id("Movies/Wide Film (2021).mp4")
    login(c)
    tech = c.get(f"/api/titles/{vid}").json()["tech"]
    size = (root / "Movies" / "Wide Film (2021).mp4").stat().st_size
    assert tech == {"resolution": "1080p", "hdr": "HDR10", "video_codec": "HEVC", "audio_codec": "AAC",
                    "audio_channels": "5.1", "container": "MP4", "size": size}
    tracks = c.get(f"/api/play/{vid}").json()["audio_tracks"]
    assert tracks == [{"id": "a1", "label": "English", "lang": "en", "detail": "AAC 5.1", "default": True},
                      {"id": "a2", "label": "Spanish · Commentary", "lang": "es", "detail": "AAC 2.0"}]
    show = c.get(f"/api/titles/{SHOW}").json()["tech"]
    one = (root / "TV Shows/My Show/Season 01/My Show - S01E01.mp4").stat().st_size
    assert show["resolution"] == "90p" and show["video_codec"] == "H.264" and show["size"] == 2 * one


def test_library_filters_and_facets(vclient):
    c = vclient
    login(c, "member")
    lib = lambda **q: c.get("/api/library", params=q).json()
    facets = lib()["facets"]
    assert facets == {"genres": ["Comedy", "Crime", "Drama", "Family"], "decades": [2020, 1990, 1950],
                      "resolutions": ["sd"], "unwatched": True}
    assert {i["id"] for i in lib(decade=1990)["items"]} == {HEAT, TOY}
    assert lib(resolution="4k")["total"] == 0 and lib(resolution="sd")["total"] == 4
    c.put(f"/api/watched/{HEAT}", headers=H)
    c.put(f"/api/watched/{EP1}", headers=H)                     # one episode: the show still counts as unwatched
    assert {i["id"] for i in lib(unwatched="true")["items"]} == {TOY, OLD, SHOW}
    assert lib(unwatched="true", decade=1990)["facets"] == facets   # facets ignore the current filters
    assert c.get("/api/library", params={"resolution": "8k"}).status_code == 400
    assert c.get("/api/library", params={"decade": 1995}).status_code == 400
    login(c, "kids")
    assert lib()["facets"]["decades"] == [2020, 1990]            # only what kids can see


def test_home_hub_fields_and_queue(vclient):
    c = vclient
    login(c, "member")
    save(c, EP1, 30, 60)
    save(c, HEAT, 100, 1000)
    home = {r["key"]: r for r in c.get("/api/home").json()["rows"]}
    cont = {i["id"]: i for i in home["continue"]["items"]}
    assert cont[EP1]["title_id"] == SHOW and cont[HEAT]["title_id"] == HEAT
    recent = {i["id"]: i for i in home["recent"]["items"]}
    assert recent[HEAT]["added_at"].endswith("Z") and ".000" not in recent[HEAT]["added_at"]
    assert recent[HEAT]["watched"] is False
    assert recent[HEAT]["art"]["backdrop"] == f"/api/art/{HEAT}/backdrop?w=640"
    assert recent[TOY]["art"]["backdrop"] is None
    c.put(f"/api/watched/{TOY}", headers=H)
    recent = {i["id"]: i for r in c.get("/api/home").json()["rows"] if r["key"] == "recent" for i in r["items"]}
    assert recent[TOY]["watched"] is True
    q = c.get(f"/api/play/{EP1}").json()["queue"]
    assert q == [{"id": EP2, "title": "S1 E2 · Beach Day", "runtime": 60, "still": None}]
