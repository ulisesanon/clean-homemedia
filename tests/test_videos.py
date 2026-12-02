import xml.etree.ElementTree as ET

import pytest

from homemedia.videos import parse

from .conftest import PASSWORD, USER

AUTH = (USER, PASSWORD)


@pytest.mark.parametrize("path,expect", [
    ("Movies/Inception (2010)/Inception (2010).mkv", dict(kind="movie", title="Inception", year=2010)),
    ("Movies/Inception.2010.1080p.BluRay.x264.mkv", dict(kind="movie", title="Inception", year=2010)),
    ("Blade Runner 2049 (2017).mp4", dict(kind="movie", title="Blade Runner 2049", year=2017)),
    ("2001 A Space Odyssey (1968).mkv", dict(kind="movie", title="2001 A Space Odyssey", year=1968)),
    ("Movies/Heat (1995)/movie.mkv", dict(kind="movie", title="Heat", year=1995)),
    ("TV Shows/The Office/Season 02/The Office - S02E05 - Halloween.mkv",
     dict(kind="episode", show="The Office", season=2, episode=5, title="Halloween")),
    ("TV Shows/The Office/Season 2/S02E05.mkv", dict(kind="episode", show="The Office", season=2, episode=5)),
    ("Doctor.Who.2005.S01E01.Rose.720p.HDTV.mkv",
     dict(kind="episode", show="Doctor Who", year=2005, season=1, episode=1, title="Rose")),
    ("Shows/Friends/Friends 3x07.avi", dict(kind="episode", show="Friends", season=3, episode=7)),
    # Radarr / Sonarr naming (TRaSH scheme with IMDb IDs and quality tags)
    ("Movies/Heat (1995) {imdb-tt0113277}/Heat (1995) {imdb-tt0113277} - [Bluray-1080p].mkv",
     dict(kind="movie", title="Heat", year=1995)),
    # Radarr's Standard Movie Format from docs/ARR.md, with an edition
    ("Movies/Heat (1995) {imdb-tt0113277}/Heat (1995) {imdb-tt0113277} {edition-Director's Cut}.mkv",
     dict(kind="movie", title="Heat", year=1995)),
    ("Heat (1995) {imdb-tt0113277} {edition-Director's Cut}.mkv", dict(kind="movie", title="Heat", year=1995)),
    ("Movies/Blade Runner 2049 (2017) {imdb-tt1856101}/Blade Runner 2049 (2017) {imdb-tt1856101}.mkv",
     dict(kind="movie", title="Blade Runner 2049", year=2017)),
    ("TV Shows/Doctor Who (2005) {imdb-tt0436992}/Season 01/Doctor Who (2005) - S01E01 - Rose [HDTV-720p].mkv",
     dict(kind="episode", show="Doctor Who", year=2005, season=1, episode=1, title="Rose")),
    ("TV Shows/The Office (US) {imdb-tt0386676}/Season 02/The Office (US) - S02E05 - Halloween.mkv",
     dict(kind="episode", show="The Office (US)", season=2, episode=5, title="Halloween")),
    ("Movies/Some.Movie.(2001).mkv", dict(kind="movie", title="Some Movie", year=2001)),
])
def test_parse(path, expect):
    got = parse(path)
    for k, v in expect.items():
        assert got[k] == v, (k, got)
    assert got["problem"] is None


def test_parse_problems():
    assert "year" in parse("Movies/Some Movie.mkv")["problem"]
    assert "season/episode" in parse("TV Shows/Lost/pilot.mkv")["problem"]
    assert parse("TV Shows/Season 1/S01E01.mkv")["problem"] is not None


@pytest.fixture
def videos(client):
    root = client.cfg.videos_dir
    (root / "Movies" / "Heat (1995)").mkdir(parents=True)
    (root / "Movies" / "Heat (1995)" / "Heat (1995).mkv").write_bytes(b"x" * 5000)
    (root / "Movies" / "Heat (1995)" / "Heat (1995).en.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHi\n")
    (root / "Movies" / "mystery.mp4").write_bytes(b"y" * 100)
    (root / "TV Shows" / "My Show" / "Season 01").mkdir(parents=True)
    (root / "TV Shows" / "My Show" / "Season 01" / "My Show - S01E01.mkv").write_bytes(b"z" * 10)
    (root / ".hidden").write_text("secret")
    client.app.state.video_scanner.scan()
    return root


def propfind(client, path, depth="1", auth=AUTH):
    return client.request("PROPFIND", path, headers={"Depth": depth}, auth=auth)


def test_webdav_auth_and_readonly(client, videos):
    assert propfind(client, "/dav/", auth=None).status_code == 401
    assert propfind(client, "/dav/", auth=(USER, "wrong")).status_code == 401
    assert client.request("OPTIONS", "/dav/").headers["DAV"] == "1"
    assert client.put("/dav/new.mkv", content=b"x", auth=AUTH).status_code == 403
    assert client.delete("/dav/Movies/mystery.mp4", auth=AUTH).status_code == 403


def test_webdav_listing(client, videos):
    r = propfind(client, "/dav/")
    assert r.status_code == 207
    ns = {"D": "DAV:"}
    root = ET.fromstring(r.text)
    hrefs = [e.text for e in root.findall(".//D:href", ns)]
    assert hrefs == ["/dav/", "/dav/Movies/", "/dav/TV%20Shows/"]  # hidden file left out
    r = propfind(client, "/dav/Movies/Heat%20(1995)/")
    root = ET.fromstring(r.text)
    files = {e.find("D:href", ns).text: e for e in root.findall("D:response", ns)}
    mkv = files["/dav/Movies/Heat%20%281995%29/Heat%20%281995%29.mkv"]
    assert mkv.find(".//D:getcontentlength", ns).text == "5000"
    assert mkv.find(".//D:resourcetype", ns).find("D:collection", ns) is None
    assert any(h.endswith(".srt") for h in files)
    assert len(ET.fromstring(propfind(client, "/dav/Movies/", depth="0").text).findall("D:response", ns)) == 1


def test_webdav_get_range_and_escape(client, videos):
    r = client.get("/dav/Movies/Heat (1995)/Heat (1995).mkv", auth=AUTH, headers={"Range": "bytes=100-199"})
    assert r.status_code == 206 and len(r.content) == 100
    assert client.head("/dav/Movies/mystery.mp4", auth=AUTH).headers["content-length"] == "100"
    assert client.get("/dav/../config.toml", auth=AUTH).status_code == 404
    assert client.get("/dav/%2e%2e/%2e%2e/etc/passwd", auth=AUTH).status_code == 404
    assert client.get("/dav/.hidden", auth=AUTH).status_code == 404


def test_video_library_and_status_page(client, videos):
    page = client.get("/status", auth=AUTH).text
    assert '1</div><div class="l">movies' in page
    assert '1</div><div class="l">TV shows' in page
    assert "mystery.mp4" in page  # flagged: no year
    (videos / "Movies" / "mystery.mp4").rename(videos / "Movies" / "Mystery (1999).mp4")
    client.app.state.video_scanner.scan()
    page = client.get("/status", auth=AUTH).text
    assert "mystery.mp4" not in page and '2</div><div class="l">movies' in page
