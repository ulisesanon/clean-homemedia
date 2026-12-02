import shutil
import sqlite3
import subprocess

from homemedia import db

from .conftest import api, make_track


def albums(client):
    return {(a["name"], a["artist"]): a for a in
            api(client, "getAlbumList2", type="alphabeticalByName", size=500)["albumList2"]["album"]}


def test_compilation_without_album_artist_is_one_album(client):
    music = client.cfg.music_dir
    for i in (1, 2, 3):
        make_track(music / "Soundtrack" / f"0{i}.mp3", f"S{i}", f"Singer {i}", "Movie Soundtrack", i)
    # A different compilation with the same name elsewhere stays separate.
    for i in (1, 2):
        make_track(music / "Other" / f"0{i}.mp3", f"O{i}", f"Band {i}", "Movie Soundtrack", i)
    client.scanner.scan()
    all_albums = api(client, "getAlbumList2", type="alphabeticalByName", size=500)["albumList2"]["album"]
    vas = [a for a in all_albums if a["artist"] == "Various Artists"]
    assert sorted(a["songCount"] for a in vas) == [2, 3]
    # Each song still shows its own artist.
    songs = api(client, "getAlbum", id=next(a for a in vas if a["songCount"] == 3)["id"])["album"]["song"]
    assert [s["artist"] for s in songs] == ["Singer 1", "Singer 2", "Singer 3"]


def test_partly_tagged_album_and_disc_folders(client):
    music = client.cfg.music_dir
    make_track(music / "Box" / "CD1" / "01.mp3", "A", "Guest", "Box Set", 1, album_artist="Main Act")
    make_track(music / "Box" / "CD2" / "01.mp3", "B", "Main Act", "Box Set", 1)  # no album-artist tag
    shutil.copy(music / "Zed" / "Second" / "folder.png", music / "Box" / "cover.png")
    client.scanner.scan()
    box = albums(client)[("Box Set", "Main Act")]
    assert box["songCount"] == 2
    assert box.get("coverArt")  # cover.png one level above CD1/CD2 is found


def test_cover_art_only_when_present(client):
    music = client.cfg.music_dir
    make_track(music / "Plain" / "01.mp3", "P", "Plain Artist", "No Art", 1)
    client.scanner.scan()
    al = albums(client)[("No Art", "Plain Artist")]
    assert "coverArt" not in al
    song = api(client, "getAlbum", id=al["id"])["album"]["song"][0]
    assert "coverArt" not in song
    first = albums(client)[("First", "The Band")]
    assert first["coverArt"]


def test_cover_cache_refreshes_when_file_changes(client, tmp_path):
    al = albums(client)[("Second", "Zed")]
    before = api(client, "getCoverArt", id=al["id"], size=50).content
    blue = tmp_path / "blue.png"
    subprocess.run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", "color=c=blue:s=120x120",
                    "-frames:v", "1", str(blue)], check=True)
    shutil.copy(blue, client.cfg.music_dir / "Zed" / "Second" / "folder.png")
    after = api(client, "getCoverArt", id=al["id"], size=50).content
    assert before != after


def test_migration_from_first_release(tmp_path):
    path = tmp_path / "old.db"
    conn = sqlite3.connect(path)
    conn.executescript("""
        CREATE TABLE songs (id TEXT PRIMARY KEY, path TEXT NOT NULL UNIQUE, mtime REAL NOT NULL,
            size INTEGER NOT NULL, title TEXT NOT NULL, album_id TEXT NOT NULL, album_name TEXT NOT NULL,
            artist_id TEXT NOT NULL, artist_name TEXT NOT NULL, track INTEGER, disc INTEGER, year INTEGER,
            genre TEXT, duration INTEGER, bitrate INTEGER, suffix TEXT NOT NULL, content_type TEXT NOT NULL,
            has_art INTEGER NOT NULL DEFAULT 0, created TEXT NOT NULL);
        INSERT INTO songs VALUES ('tr1','a.mp3',123,1,'t','al','A','ar','B',1,1,2000,NULL,1,128,'mp3','audio/mpeg',0,'x');
    """)
    conn.commit(); conn.close()
    db.init(path)
    conn = db.connect(path)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(songs)")}
    assert {"album_artist_tag", "folder"} <= cols
    assert conn.execute("SELECT mtime FROM songs").fetchone()[0] == 0  # forces a rescan
    db.init(path)  # running again is harmless
