"""Artwork: full-size originals sent untouched, bounded decoding, safe cache writes."""

import io
import threading

from PIL import Image

from homemedia import subsonic
from homemedia.fileutil import write_atomic

from .conftest import api


def _album_with_folder_art(client):
    albums = api(client, "getAlbumList2", type="alphabeticalByName")["albumList2"]["album"]
    return next(a for a in albums if a["name"] == "Second")["coverArt"]


def test_full_size_cover_is_the_original_file(client):
    cid = _album_with_folder_art(client)
    original = (client.cfg.music_dir / "Zed" / "Second" / "folder.png").read_bytes()
    r = api(client, "getCoverArt", id=cid)
    assert r.content == original and r.headers["content-type"] == "image/png"
    assert not list(client.cfg.cache_dir.glob("cover-*"))   # nothing decoded or cached


def test_resized_cover_is_cached(client):
    cid = _album_with_folder_art(client)
    r = api(client, "getCoverArt", id=cid, size=100)
    assert r.headers["content-type"] == "image/jpeg" and Image.open(io.BytesIO(r.content)).size == (100, 100)
    assert len(list(client.cfg.cache_dir.glob("cover-*-100.jpg"))) == 1
    assert not list(client.cfg.cache_dir.glob("*.part"))


def test_huge_png_is_not_decoded(client, monkeypatch):
    monkeypatch.setattr(subsonic, "MAX_DECODE_PIXELS", 1000)   # the 300x300 test cover counts as "huge"
    cid = _album_with_folder_art(client)
    r = api(client, "getCoverArt", id=cid, size=100)
    original = (client.cfg.music_dir / "Zed" / "Second" / "folder.png").read_bytes()
    assert r.content == original


def test_write_atomic_under_concurrency(tmp_path):
    target = tmp_path / "cache" / "x.jpg"
    payloads = [bytes([i]) * 200_000 for i in range(8)]
    threads = [threading.Thread(target=write_atomic, args=(target, p)) for p in payloads]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert target.read_bytes() in payloads          # one complete version, never a mix
    assert [p.name for p in target.parent.iterdir()] == ["x.jpg"]   # no leftover temp files


def test_same_new_poster_opened_twice_at_once(vclient):
    md = vclient.app.state.metadata
    for f in (md.art_dir / "original").glob("*"):
        f.unlink()
    errors = []

    def fetch():
        try:
            assert md._original("/heat.jpg")
            assert md.resized("/heat.jpg", 342)
        except Exception as e:  # pragma: no cover - reported below
            errors.append(e)

    threads = [threading.Thread(target=fetch) for _ in range(6)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    assert not list(md.art_dir.rglob("*.part"))
