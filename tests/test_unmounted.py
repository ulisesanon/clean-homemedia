import shutil

from .conftest import api


def test_empty_music_folder_does_not_wipe_library(client):
    """An unmounted drive looks like an empty folder; the library must survive it."""
    def count():
        return len(api(client, "search3", query="", songCount=100)["searchResult3"]["song"])

    before = count()
    music = client.cfg.music_dir
    shutil.move(str(music), str(music.parent / "stash"))
    music.mkdir()
    client.scanner.scan()
    assert count() == before
    # Once the files are back, everything is still there and still works.
    music.rmdir()
    shutil.move(str(music.parent / "stash"), str(music))
    client.scanner.scan()
    assert count() == before


def test_empty_videos_folder_does_not_wipe_videos(client):
    root = client.cfg.videos_dir
    (root / "Movies").mkdir(parents=True)
    (root / "Movies" / "Heat (1995).mkv").write_bytes(b"x")
    vs = client.app.state.video_scanner
    vs.scan()
    shutil.rmtree(root)
    root.mkdir()
    vs.scan()
    import sqlite3
    n = sqlite3.connect(client.cfg.db_path).execute("SELECT COUNT(*) FROM videos").fetchone()[0]
    assert n == 1
