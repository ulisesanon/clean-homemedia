import xml.etree.ElementTree as ET

from .conftest import PASSWORD, USER, api


def test_auth(client):
    assert api(client, "ping")["status"] == "ok"
    bad = client.get("/rest/ping", params={"u": USER, "p": "nope", "f": "json"}).json()
    assert bad["subsonic-response"]["error"]["code"] == 40
    enc = "enc:" + PASSWORD.encode().hex()
    ok = client.get("/rest/ping", params={"u": USER, "p": enc, "f": "json"}).json()
    assert ok["subsonic-response"]["status"] == "ok"


def test_xml_default(client):
    r = client.get("/rest/getArtists", params={"u": USER, "p": PASSWORD})
    root = ET.fromstring(r.text)
    ns = "{http://subsonic.org/restapi}"
    assert root.get("status") == "ok"
    names = [a.get("name") for a in root.iter(ns + "artist")]
    assert names == ["The Band", "Zed"]


def test_browse(client):
    arts = api(client, "getArtists")["artists"]["index"]
    band = arts[0]["artist"][0]
    assert arts[0]["name"] == "B"  # "The Band" sorts under B
    artist = api(client, "getArtist", id=band["id"])["artist"]
    assert artist["albumCount"] == 1
    album = api(client, "getAlbum", id=artist["album"][0]["id"])["album"]
    assert [s["title"] for s in album["song"]] == ["Song A", "Song B"]
    assert album["year"] == 2001 and album["genre"] == "Rock"
    song = api(client, "getSong", id=album["song"][0]["id"])["song"]
    assert song["duration"] == 2


def test_track_artist_resolves(client):
    res = api(client, "search3", query="Song C")["searchResult3"]
    song = res["song"][0]
    assert song["artist"] == "Zed feat. X"
    assert api(client, "getArtist", id=song["artistId"])["status"] == "ok"
    album = api(client, "getAlbum", id=song["albumId"])["album"]
    assert album["artist"] == "Zed"


def test_lists_and_search(client):
    for t in ("newest", "random", "alphabeticalByName", "alphabeticalByArtist", "frequent", "recent", "starred"):
        assert api(client, "getAlbumList2", type=t)["status"] == "ok", t
    assert len(api(client, "getAlbumList2", type="byGenre", genre="Rock")["albumList2"]["album"]) == 2
    everything = api(client, "search3", query='""', songCount=100)["searchResult3"]
    assert len(everything["song"]) == 3
    assert api(client, "getRandomSongs", size=2)["randomSongs"]["song"].__len__() == 2


def test_stream_and_cover(client):
    song = api(client, "search3", query="Song A")["searchResult3"]["song"][0]
    r = api(client, "stream", id=song["id"])
    assert r.headers["content-type"] == "audio/mpeg" and len(r.content) > 1000
    part = client.get("/rest/stream", params={"u": USER, "p": PASSWORD, "id": song["id"]},
                      headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100
    tr = api(client, "stream", id=song["id"], maxBitRate=64, format="mp3")
    assert len(tr.content) > 1000
    # embedded art (mp3) and folder.png (flac album)
    for cid in (song["albumId"], api(client, "search3", query="Song C")["searchResult3"]["song"][0]["albumId"]):
        img = api(client, "getCoverArt", id=cid, size=100)
        assert img.headers["content-type"] == "image/jpeg"
    assert api(client, "getCoverArt", id="al-missing")["error"]["code"] == 70


def test_stars_scrobble_playlists(client):
    song = api(client, "search3", query="Song B")["searchResult3"]["song"][0]
    api(client, "star", id=song["id"], albumId=song["albumId"])
    starred = api(client, "getStarred2")["starred2"]
    assert len(starred["song"]) == 1 and len(starred["album"]) == 1
    api(client, "scrobble", id=song["id"])
    assert api(client, "getAlbumList2", type="frequent")["albumList2"]["album"][0]["id"] == song["albumId"]

    pl = api(client, "createPlaylist", name="Mix", songId=song["id"])["playlist"]
    api(client, "updatePlaylist", playlistId=pl["id"], songIdToAdd=song["id"], name="Mix 2")
    got = api(client, "getPlaylist", id=pl["id"])["playlist"]
    assert got["name"] == "Mix 2" and got["songCount"] == 2
    api(client, "updatePlaylist", playlistId=pl["id"], songIndexToRemove=0)
    assert api(client, "getPlaylist", id=pl["id"])["playlist"]["songCount"] == 1
    api(client, "deletePlaylist", id=pl["id"])
    assert api(client, "getPlaylists")["playlists"] == {"playlist": []} or not api(client, "getPlaylists")["playlists"].get("playlist")


def test_ids_stable_across_rescan_and_removal(client):
    before = {s["id"] for s in api(client, "search3", query="", songCount=100)["searchResult3"]["song"]}
    client.scanner.scan(full=True)
    after = {s["id"] for s in api(client, "search3", query="", songCount=100)["searchResult3"]["song"]}
    assert before == after
    (client.cfg.music_dir / "Zed" / "Second" / "01.flac").unlink()
    client.scanner.scan()
    assert len(api(client, "getArtists")["artists"]["index"]) == 1
    assert len(api(client, "getAlbumList2", type="newest")["albumList2"]["album"]) == 1


def test_status_page(client):
    assert client.get("/status").status_code == 401
    r = client.get("/status", auth=(USER, PASSWORD))
    assert r.status_code == 200 and "3</div><div class=\"l\">songs" in r.text


def test_abandoned_transcode_stops_ffmpeg(client):
    import asyncio

    from homemedia import subsonic

    song = api(client, "search3", query="Song C")["searchResult3"]["song"][0]
    path = client.cfg.music_dir / "Zed" / "Second" / "01.flac"

    async def take_one_chunk_then_disconnect():
        resp = subsonic._transcode(path, "mp3", 64)
        it = resp.body_iterator
        first = await it.__anext__()
        await it.aclose()  # what happens when the phone goes away mid-song
        return first, resp.ffmpeg_procs[0]

    first, proc = asyncio.run(take_one_chunk_then_disconnect())
    assert first and proc.returncode is not None


def test_opensubsonic_extensions_without_login(client):
    r = client.get("/rest/getOpenSubsonicExtensions", params={"f": "json"}).json()["subsonic-response"]
    assert r["status"] == "ok" and r["openSubsonicExtensions"]
