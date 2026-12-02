"""Subsonic / OpenSubsonic API.

This is the protocol music apps like Amperfy (iPhone, with CarPlay and offline
downloads), play:Sub, Symfonium and Feishin speak. Implementing it lets us use
those apps instead of writing our own.

Spec: http://www.subsonic.org/pages/api.jsp and https://opensubsonic.netlify.app
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import json
import logging
import shutil
import threading
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, Response, StreamingResponse

from . import __version__, db
from .config import Config
from .fileutil import write_atomic
from .scanner import Scanner, extract_embedded_art, now_iso
from .security import LoginGuard, client_ip, minutes

log = logging.getLogger("homemedia.subsonic")

API_VERSION = "1.16.1"
XMLNS = "http://subsonic.org/restapi"


class ApiError(Exception):
    # 0 generic, 10 missing parameter, 40 wrong username/password, 70 not found
    def __init__(self, code: int, message: str):
        self.code = code
        self.message = message


# --------------------------------------------------------------------------
# Response encoding (XML is the default; JSON when f=json)
# --------------------------------------------------------------------------

def _xml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _to_xml(parent: ET.Element, data: dict) -> None:
    for key, val in data.items():
        if val is None:
            continue
        if key == "value":  # text content (e.g. <genre>Rock</genre>)
            parent.text = _xml_value(val)
        elif isinstance(val, dict):
            _to_xml(ET.SubElement(parent, key), val)
        elif isinstance(val, list):
            for item in val:
                child = ET.SubElement(parent, key)
                if isinstance(item, dict):
                    _to_xml(child, item)
                else:
                    child.text = _xml_value(item)
        else:
            parent.set(key, _xml_value(val))


def _strip_none(obj):
    if isinstance(obj, dict):
        return {k: _strip_none(v) for k, v in obj.items() if v is not None}
    if isinstance(obj, list):
        return [_strip_none(v) for v in obj]
    return obj


def render(params: "Params", body: dict | None = None, error: ApiError | None = None) -> Response:
    resp = {
        "status": "failed" if error else "ok",
        "version": API_VERSION,
        "type": "homemedia",
        "serverVersion": __version__,
        "openSubsonic": True,
    }
    if error:
        resp["error"] = {"code": error.code, "message": error.message}
    if body:
        resp.update(body)

    fmt = params.get("f", "xml")
    if fmt in ("json", "jsonp"):
        text = json.dumps({"subsonic-response": _strip_none(resp)}, ensure_ascii=False)
        callback = params.get("callback")
        if fmt == "jsonp" and callback:
            return Response(f"{callback}({text});", media_type="application/javascript")
        return Response(text, media_type="application/json")

    root = ET.Element("subsonic-response", {"xmlns": XMLNS})
    _to_xml(root, resp)
    text = '<?xml version="1.0" encoding="UTF-8"?>' + ET.tostring(root, encoding="unicode")
    return Response(text, media_type="application/xml")


# --------------------------------------------------------------------------
# Parameters (query string and/or form body; many params can repeat)
# --------------------------------------------------------------------------

class Params:
    def __init__(self, items: list[tuple[str, str]]):
        self._items = items

    def get(self, key: str, default=None):
        for k, v in self._items:
            if k == key:
                return v
        return default

    def getlist(self, key: str) -> list[str]:
        return [v for k, v in self._items if k == key]

    def require(self, key: str) -> str:
        v = self.get(key)
        if v is None or v == "":
            raise ApiError(10, f"Required parameter '{key}' is missing")
        return v

    def int(self, key: str, default: int | None = None, maximum: int | None = None) -> int | None:
        v = self.get(key)
        if v is None or v == "":
            return default
        try:
            n = int(v)
        except ValueError:
            raise ApiError(0, f"Parameter '{key}' must be a number")
        if maximum is not None:
            n = min(n, maximum)
        return n

    def bool(self, key: str, default: bool = False) -> bool:
        v = self.get(key)
        if v is None:
            return default
        return v.lower() in ("true", "1", "yes")


# --------------------------------------------------------------------------
# Object formatting
# --------------------------------------------------------------------------

class Ctx:
    """Per-request helpers: DB connection plus starred / play-count lookups."""

    def __init__(self, cfg: Config, scanner: Scanner):
        self.cfg = cfg
        self.scanner = scanner
        self.conn = db.connect(cfg.db_path)
        self._stars: dict[str, str] | None = None

    def close(self):
        self.conn.close()

    def q(self, sql: str, args=()) -> list:
        return self.conn.execute(sql, args).fetchall()

    def one(self, sql: str, args=()):
        return self.conn.execute(sql, args).fetchone()

    @property
    def stars(self) -> dict[str, str]:
        if self._stars is None:
            self._stars = {r["item_id"]: r["created"] for r in self.q("SELECT * FROM stars")}
        return self._stars

    # --- formatters ---

    def song(self, r) -> dict:
        return {
            "id": r["id"],
            "parent": r["album_id"],
            "isDir": False,
            "title": r["title"],
            "album": r["album_name"],
            "artist": r["artist_name"],
            "track": r["track"],
            "discNumber": r["disc"],
            "year": r["year"],
            "genre": r["genre"],
            # Only advertise art that exists, so apps show their own placeholder
            # instead of making requests that fail.
            "coverArt": r["id"] if r["has_art"] else (r["album_id"] if r["album_has_art"] else None),
            "size": r["size"],
            "contentType": r["content_type"],
            "suffix": r["suffix"],
            "duration": r["duration"],
            "bitRate": r["bitrate"],
            "path": r["path"],
            "albumId": r["album_id"],
            "artistId": r["artist_id"],
            "type": "music",
            "mediaType": "song",
            "isVideo": False,
            "created": r["created"],
            "starred": self.stars.get(r["id"]),
            "playCount": r["play_count"] if "play_count" in r.keys() else None,
        }

    def album(self, r) -> dict:
        return {
            "id": r["id"],
            "name": r["name"],
            "title": r["name"],
            "album": r["name"],
            "artist": r["artist_name"],
            "artistId": r["artist_id"],
            "coverArt": r["id"] if (r["cover_file"] or r["cover_song"]) else None,
            "songCount": r["song_count"],
            "duration": r["duration"] or 0,
            "created": r["created"],
            "year": r["year"],
            "genre": r["genre"],
            "isDir": True,
            "parent": r["artist_id"],
            "starred": self.stars.get(r["id"]),
            "playCount": r["play_count"] or 0,
        }

    def artist(self, r) -> dict:
        return {
            "id": r["id"],
            "name": r["name"],
            "albumCount": r["album_count"],
            "coverArt": r["id"] if r["has_art"] else None,
            "starred": self.stars.get(r["id"]),
        }


SONG_SQL = """
    SELECT s.*, p.count AS play_count,
           (al.cover_file IS NOT NULL OR al.cover_song IS NOT NULL) AS album_has_art
    FROM songs s
    LEFT JOIN plays p ON p.song_id = s.id
    LEFT JOIN albums al ON al.id = s.album_id
"""
SONG_ORDER = " ORDER BY s.disc, s.track, s.title"

ALBUM_SQL = """
    SELECT a.*, COUNT(s.id) AS song_count, SUM(s.duration) AS duration,
           SUM(COALESCE(p.count, 0)) AS play_count, MAX(p.last_played) AS last_played
    FROM albums a
    JOIN songs s ON s.album_id = a.id
    LEFT JOIN plays p ON p.song_id = s.id
"""

ARTIST_SQL = """
    SELECT ar.*, (SELECT COUNT(*) FROM albums al WHERE al.artist_id = ar.id) AS album_count,
           EXISTS (SELECT 1 FROM albums al WHERE al.artist_id = ar.id
                   AND (al.cover_file IS NOT NULL OR al.cover_song IS NOT NULL)) AS has_art
    FROM artists ar
"""


def _index_artists(ctx: Ctx, rows) -> list[dict]:
    groups: dict[str, list[dict]] = {}
    for r in rows:
        first = (r["sort_name"][:1] or "#").upper()
        key = first if first.isalpha() else "#"
        groups.setdefault(key, []).append(ctx.artist(r))
    return [{"name": k, "artist": groups[k]} for k in sorted(groups)]


# --------------------------------------------------------------------------
# Endpoints
# --------------------------------------------------------------------------

Handler = Callable[[Ctx, Params], "dict | Response | None"]
HANDLERS: dict[str, Handler] = {}


def endpoint(*names: str):
    def deco(fn):
        for n in names:
            HANDLERS[n] = fn
        return fn
    return deco


@endpoint("ping")
def ping(ctx, p):
    return {}


@endpoint("getLicense")
def get_license(ctx, p):
    return {"license": {"valid": True, "email": "", "licenseExpires": "2099-12-31T00:00:00.000Z"}}


@endpoint("getOpenSubsonicExtensions")
def get_extensions(ctx, p):
    return {"openSubsonicExtensions": [{"name": "formPost", "versions": [1]}]}


@endpoint("getMusicFolders")
def get_music_folders(ctx, p):
    return {"musicFolders": {"musicFolder": [{"id": 1, "name": "Music"}]}}


@endpoint("getUser")
def get_user(ctx, p):
    return {
        "user": {
            "username": ctx.cfg.username,
            "scrobblingEnabled": True,
            "adminRole": True,
            "settingsRole": True,
            "downloadRole": True,
            "uploadRole": False,
            "playlistRole": True,
            "coverArtRole": True,
            "commentRole": False,
            "podcastRole": False,
            "streamRole": True,
            "jukeboxRole": False,
            "shareRole": False,
            "videoConversionRole": False,
            "folder": [1],
        }
    }


@endpoint("getScanStatus")
def get_scan_status(ctx, p):
    return {"scanStatus": {"scanning": ctx.scanner.scanning, "count": ctx.scanner.count}}


@endpoint("startScan")
def start_scan(ctx, p):
    ctx.scanner.scan_in_background(full=p.bool("fullScan"))
    return {"scanStatus": {"scanning": True, "count": ctx.scanner.count}}


# --- browsing by tags (ID3) ---

@endpoint("getArtists")
def get_artists(ctx, p):
    rows = ctx.q(ARTIST_SQL + " WHERE album_count > 0 ORDER BY ar.sort_name COLLATE NOCASE")
    return {"artists": {"ignoredArticles": "The A An", "index": _index_artists(ctx, rows)}}


@endpoint("getArtist")
def get_artist(ctx, p):
    aid = p.require("id")
    r = ctx.one(ARTIST_SQL + " WHERE ar.id = ?", (aid,))
    if not r:
        raise ApiError(70, "Artist not found")
    albums = ctx.q(ALBUM_SQL + " WHERE a.artist_id = ? GROUP BY a.id ORDER BY a.year, a.name", (aid,))
    out = ctx.artist(r)
    out["album"] = [ctx.album(a) for a in albums]
    return {"artist": out}


@endpoint("getAlbum")
def get_album(ctx, p):
    aid = p.require("id")
    r = ctx.one(ALBUM_SQL + " WHERE a.id = ? GROUP BY a.id", (aid,))
    if not r:
        raise ApiError(70, "Album not found")
    songs = ctx.q(SONG_SQL + " WHERE s.album_id = ?" + SONG_ORDER, (aid,))
    out = ctx.album(r)
    out["song"] = [ctx.song(s) for s in songs]
    return {"album": out}


@endpoint("getSong")
def get_song(ctx, p):
    r = ctx.one(SONG_SQL + " WHERE s.id = ?", (p.require("id"),))
    if not r:
        raise ApiError(70, "Song not found")
    return {"song": ctx.song(r)}


@endpoint("getGenres")
def get_genres(ctx, p):
    rows = ctx.q(
        """SELECT genre, COUNT(*) AS songs, COUNT(DISTINCT album_id) AS albums
           FROM songs WHERE genre IS NOT NULL GROUP BY genre ORDER BY genre COLLATE NOCASE"""
    )
    return {
        "genres": {
            "genre": [
                {"value": r["genre"], "songCount": r["songs"], "albumCount": r["albums"]}
                for r in rows
            ]
        }
    }


# --- browsing by folders (older clients) ---

@endpoint("getIndexes")
def get_indexes(ctx, p):
    rows = ctx.q(ARTIST_SQL + " WHERE album_count > 0 ORDER BY ar.sort_name COLLATE NOCASE")
    return {
        "indexes": {
            "ignoredArticles": "The A An",
            "lastModified": 0,
            "index": _index_artists(ctx, rows),
        }
    }


@endpoint("getMusicDirectory")
def get_music_directory(ctx, p):
    did = p.require("id")
    if did.startswith("ar"):
        r = ctx.one(ARTIST_SQL + " WHERE ar.id = ?", (did,))
        if not r:
            raise ApiError(70, "Directory not found")
        albums = ctx.q(ALBUM_SQL + " WHERE a.artist_id = ? GROUP BY a.id ORDER BY a.year, a.name", (did,))
        children = []
        for a in albums:
            d = ctx.album(a)
            d["title"] = a["name"]
            children.append(d)
        return {"directory": {"id": did, "name": r["name"], "child": children}}
    if did.startswith("al"):
        r = ctx.one("SELECT * FROM albums WHERE id = ?", (did,))
        if not r:
            raise ApiError(70, "Directory not found")
        songs = ctx.q(SONG_SQL + " WHERE s.album_id = ?" + SONG_ORDER, (did,))
        return {
            "directory": {
                "id": did,
                "name": r["name"],
                "parent": r["artist_id"],
                "child": [ctx.song(s) for s in songs],
            }
        }
    raise ApiError(70, "Directory not found")


# --- lists ---

def _album_list(ctx, p) -> list[dict]:
    ltype = p.require("type")
    size = p.int("size", 10, maximum=500)
    offset = p.int("offset", 0)
    where, order, args = "", "a.name COLLATE NOCASE", []

    if ltype == "random":
        order = "RANDOM()"
    elif ltype == "newest":
        order = "a.created DESC, a.name"
    elif ltype in ("frequent", "highest"):
        where, order = "HAVING play_count > 0", "play_count DESC"
    elif ltype == "recent":
        where, order = "HAVING last_played IS NOT NULL", "last_played DESC"
    elif ltype == "starred":
        where = "HAVING a.id IN (SELECT item_id FROM stars)"
    elif ltype == "alphabeticalByName":
        order = "a.name COLLATE NOCASE"
    elif ltype == "alphabeticalByArtist":
        order = "a.artist_name COLLATE NOCASE, a.year, a.name COLLATE NOCASE"
    elif ltype == "byYear":
        y1, y2 = p.int("fromYear", 0), p.int("toYear", 9999)
        lo, hi = min(y1, y2), max(y1, y2)
        where, args = "HAVING a.year BETWEEN ? AND ?", [lo, hi]
        order = "a.year" + (" DESC" if y1 > y2 else "")
    elif ltype == "byGenre":
        where, args = "HAVING a.genre = ?", [p.require("genre")]
    else:
        raise ApiError(0, f"Unknown list type '{ltype}'")

    rows = ctx.q(
        ALBUM_SQL + f" GROUP BY a.id {where} ORDER BY {order} LIMIT ? OFFSET ?",
        (*args, size, offset),
    )
    return [ctx.album(r) for r in rows]


@endpoint("getAlbumList2")
def get_album_list2(ctx, p):
    return {"albumList2": {"album": _album_list(ctx, p)}}


@endpoint("getAlbumList")
def get_album_list(ctx, p):
    return {"albumList": {"album": _album_list(ctx, p)}}


@endpoint("getRandomSongs")
def get_random_songs(ctx, p):
    size = p.int("size", 10, maximum=500)
    where, args = ["1=1"], []
    if p.get("genre"):
        where.append("s.genre = ?")
        args.append(p.get("genre"))
    if p.get("fromYear"):
        where.append("s.year >= ?")
        args.append(p.int("fromYear"))
    if p.get("toYear"):
        where.append("s.year <= ?")
        args.append(p.int("toYear"))
    rows = ctx.q(SONG_SQL + f" WHERE {' AND '.join(where)} ORDER BY RANDOM() LIMIT ?", (*args, size))
    return {"randomSongs": {"song": [ctx.song(r) for r in rows]}}


@endpoint("getSongsByGenre")
def get_songs_by_genre(ctx, p):
    count = p.int("count", 10, maximum=500)
    offset = p.int("offset", 0)
    rows = ctx.q(
        SONG_SQL + " WHERE s.genre = ? ORDER BY s.artist_name, s.album_name, s.disc, s.track LIMIT ? OFFSET ?",
        (p.require("genre"), count, offset),
    )
    return {"songsByGenre": {"song": [ctx.song(r) for r in rows]}}


# --- search ---

def _search(ctx, p) -> dict:
    query = (p.get("query") or "").strip().strip('"').strip()
    like = f"%{query}%"
    match_all = query == "" or query == "*"

    def page(prefix, default):
        return p.int(prefix + "Count", default, maximum=1000), p.int(prefix + "Offset", 0)

    ac, ao = page("artist", 20)
    bc, bo = page("album", 20)
    sc, so = page("song", 20)

    if match_all:
        artists = ctx.q(ARTIST_SQL + " ORDER BY ar.sort_name COLLATE NOCASE LIMIT ? OFFSET ?", (ac, ao))
        albums = ctx.q(ALBUM_SQL + " GROUP BY a.id ORDER BY a.name COLLATE NOCASE LIMIT ? OFFSET ?", (bc, bo))
        songs = ctx.q(SONG_SQL + " ORDER BY s.path LIMIT ? OFFSET ?", (sc, so))
    else:
        artists = ctx.q(
            ARTIST_SQL + " WHERE ar.name LIKE ? ORDER BY ar.sort_name COLLATE NOCASE LIMIT ? OFFSET ?",
            (like, ac, ao),
        )
        albums = ctx.q(
            ALBUM_SQL + " WHERE a.name LIKE ? OR a.artist_name LIKE ? GROUP BY a.id"
            " ORDER BY a.name COLLATE NOCASE LIMIT ? OFFSET ?",
            (like, like, bc, bo),
        )
        songs = ctx.q(
            SONG_SQL + " WHERE s.title LIKE ? OR s.artist_name LIKE ? OR s.album_name LIKE ?"
            " ORDER BY s.title COLLATE NOCASE LIMIT ? OFFSET ?",
            (like, like, like, sc, so),
        )
    return {
        "artist": [ctx.artist(r) for r in artists],
        "album": [ctx.album(r) for r in albums],
        "song": [ctx.song(r) for r in songs],
    }


@endpoint("search3")
def search3(ctx, p):
    return {"searchResult3": _search(ctx, p)}


@endpoint("search2")
def search2(ctx, p):
    return {"searchResult2": _search(ctx, p)}


# --- stars / favourites ---

def _starred(ctx) -> dict:
    ids = list(ctx.stars)
    if not ids:
        return {"artist": [], "album": [], "song": []}
    marks = ",".join("?" * len(ids))
    return {
        "artist": [ctx.artist(r) for r in ctx.q(ARTIST_SQL + f" WHERE ar.id IN ({marks})", ids)],
        "album": [ctx.album(r) for r in ctx.q(ALBUM_SQL + f" WHERE a.id IN ({marks}) GROUP BY a.id", ids)],
        "song": [ctx.song(r) for r in ctx.q(SONG_SQL + f" WHERE s.id IN ({marks})", ids)],
    }


@endpoint("getStarred2")
def get_starred2(ctx, p):
    return {"starred2": _starred(ctx)}


@endpoint("getStarred")
def get_starred(ctx, p):
    return {"starred": _starred(ctx)}


def _star_ids(p) -> list[str]:
    return p.getlist("id") + p.getlist("albumId") + p.getlist("artistId")


@endpoint("star")
def star(ctx, p):
    created = now_iso()
    ctx.conn.executemany(
        "INSERT OR IGNORE INTO stars (item_id, created) VALUES (?, ?)",
        [(i, created) for i in _star_ids(p)],
    )
    ctx.conn.commit()
    return {}


@endpoint("unstar")
def unstar(ctx, p):
    ctx.conn.executemany("DELETE FROM stars WHERE item_id = ?", [(i,) for i in _star_ids(p)])
    ctx.conn.commit()
    return {}


@endpoint("scrobble")
def scrobble(ctx, p):
    if not p.bool("submission", True):
        return {}  # "now playing" notification; we don't track that yet
    played = now_iso()
    for sid in p.getlist("id"):
        ctx.conn.execute(
            """INSERT INTO plays (song_id, count, last_played) VALUES (?, 1, ?)
               ON CONFLICT(song_id) DO UPDATE SET count = count + 1, last_played = excluded.last_played""",
            (sid, played),
        )
    ctx.conn.commit()
    return {}


# --- playlists ---

def _playlist(ctx, r, with_songs: bool) -> dict:
    songs = ctx.q(
        SONG_SQL + " JOIN playlist_songs ps ON ps.song_id = s.id WHERE ps.playlist_id = ?"
        " ORDER BY ps.position",
        (r["id"],),
    )
    out = {
        "id": str(r["id"]),
        "name": r["name"],
        "comment": r["comment"],
        "owner": ctx.cfg.username,
        "public": bool(r["public"]),
        "songCount": len(songs),
        "duration": sum(s["duration"] or 0 for s in songs),
        "created": r["created"],
        "changed": r["changed"],
        "coverArt": songs[0]["album_id"] if songs else None,
    }
    if with_songs:
        out["entry"] = [ctx.song(s) for s in songs]
    return out


def _get_playlist_row(ctx, pid: str):
    try:
        r = ctx.one("SELECT * FROM playlists WHERE id = ?", (int(pid),))
    except ValueError:
        r = None
    if not r:
        raise ApiError(70, "Playlist not found")
    return r


def _set_playlist_songs(ctx, pid: int, song_ids: list[str]) -> None:
    ctx.conn.execute("DELETE FROM playlist_songs WHERE playlist_id = ?", (pid,))
    ctx.conn.executemany(
        "INSERT INTO playlist_songs (playlist_id, position, song_id) VALUES (?, ?, ?)",
        [(pid, i, sid) for i, sid in enumerate(song_ids)],
    )


@endpoint("getPlaylists")
def get_playlists(ctx, p):
    rows = ctx.q("SELECT * FROM playlists ORDER BY name COLLATE NOCASE")
    return {"playlists": {"playlist": [_playlist(ctx, r, False) for r in rows]}}


@endpoint("getPlaylist")
def get_playlist(ctx, p):
    return {"playlist": _playlist(ctx, _get_playlist_row(ctx, p.require("id")), True)}


@endpoint("createPlaylist")
def create_playlist(ctx, p):
    now = now_iso()
    song_ids = p.getlist("songId")
    if p.get("playlistId"):
        r = _get_playlist_row(ctx, p.get("playlistId"))
        pid = r["id"]
        if p.get("name"):
            ctx.conn.execute("UPDATE playlists SET name = ? WHERE id = ?", (p.get("name"), pid))
        ctx.conn.execute("UPDATE playlists SET changed = ? WHERE id = ?", (now, pid))
    else:
        cur = ctx.conn.execute(
            "INSERT INTO playlists (name, created, changed) VALUES (?, ?, ?)",
            (p.require("name"), now, now),
        )
        pid = cur.lastrowid
    _set_playlist_songs(ctx, pid, song_ids)
    ctx.conn.commit()
    r = ctx.one("SELECT * FROM playlists WHERE id = ?", (pid,))
    return {"playlist": _playlist(ctx, r, True)}


@endpoint("updatePlaylist")
def update_playlist(ctx, p):
    r = _get_playlist_row(ctx, p.require("playlistId"))
    pid = r["id"]
    if p.get("name") is not None:
        ctx.conn.execute("UPDATE playlists SET name = ? WHERE id = ?", (p.get("name"), pid))
    if p.get("comment") is not None:
        ctx.conn.execute("UPDATE playlists SET comment = ? WHERE id = ?", (p.get("comment"), pid))
    if p.get("public") is not None:
        ctx.conn.execute("UPDATE playlists SET public = ? WHERE id = ?", (int(p.bool("public")), pid))

    current = [x["song_id"] for x in ctx.q(
        "SELECT song_id FROM playlist_songs WHERE playlist_id = ? ORDER BY position", (pid,)
    )]
    remove = set()
    for idx in p.getlist("songIndexToRemove"):
        try:
            remove.add(int(idx))
        except ValueError:
            pass
    current = [sid for i, sid in enumerate(current) if i not in remove]
    current += p.getlist("songIdToAdd")
    _set_playlist_songs(ctx, pid, current)
    ctx.conn.execute("UPDATE playlists SET changed = ? WHERE id = ?", (now_iso(), pid))
    ctx.conn.commit()
    return {}


@endpoint("deletePlaylist")
def delete_playlist(ctx, p):
    r = _get_playlist_row(ctx, p.require("id"))
    ctx.conn.execute("DELETE FROM playlists WHERE id = ?", (r["id"],))
    ctx.conn.commit()
    return {}


# --- media: cover art, streaming ---

def _cover_source(ctx, cid: str) -> tuple[Path, bool] | None:
    """Find where an item's cover lives: (file path, is_embedded_in_audio_file)."""
    album = None
    if cid.startswith("al"):
        album = ctx.one("SELECT * FROM albums WHERE id = ?", (cid,))
    elif cid.startswith("tr"):
        s = ctx.one("SELECT * FROM songs WHERE id = ?", (cid,))
        if s is None:
            return None
        if s["has_art"]:
            return ctx.cfg.music_dir / s["path"], True
        album = ctx.one("SELECT * FROM albums WHERE id = ?", (s["album_id"],))
    elif cid.startswith("ar"):
        album = ctx.one(
            "SELECT * FROM albums WHERE artist_id = ? AND (cover_file IS NOT NULL OR cover_song IS NOT NULL)"
            " ORDER BY year DESC LIMIT 1",
            (cid,),
        )
    if album is None:
        return None
    if album["cover_file"] and Path(album["cover_file"]).is_file():
        return Path(album["cover_file"]), False
    if album["cover_song"]:
        s = ctx.one("SELECT path FROM songs WHERE id = ?", (album["cover_song"],))
        if s:
            return ctx.cfg.music_dir / s["path"], True
    return None


def _image_type(data: bytes) -> str:
    if data[:8] == b"\x89PNG\r\n\x1a\n":
        return "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return "image/jpeg"


# Decoding a picture can use a lot of memory (an 8000x8000 PNG is ~190 MB), so
# only two are decoded at once, and huge PNGs are sent as they are.
_decode_slots = threading.BoundedSemaphore(2)
MAX_DECODE_PIXELS = 40_000_000


@endpoint("getCoverArt")
def get_cover_art(ctx, p):
    cid = p.require("id")
    size = p.int("size")
    if size is not None:
        size = max(16, min(size, 2000))
    source = _cover_source(ctx, cid)
    if source is None:
        raise ApiError(70, "Cover art not found")
    path, embedded = source
    try:
        st = path.stat()
    except OSError:
        raise ApiError(70, "Cover art not found")
    # The cache name includes the source file's identity and change time, so
    # replacing cover.jpg (or re-tagging a song) shows the new art.
    headers = {"Cache-Control": "max-age=86400"}
    if size is None:
        # Full size: send the original picture untouched (no decoding at all).
        if not embedded:
            with open(path, "rb") as f:
                head = f.read(12)
            return FileResponse(path, media_type=_image_type(head), headers=headers)
        data = extract_embedded_art(path)
        if not data:
            raise ApiError(70, "Cover art not found")
        return Response(data, media_type=_image_type(data), headers=headers)

    key = hashlib.sha1(f"{path}|{st.st_mtime}|{st.st_size}".encode()).hexdigest()[:16]
    cache = ctx.cfg.cache_dir / f"cover-{key}-{size}.jpg"
    if cache.is_file():
        return FileResponse(cache, media_type="image/jpeg", headers=headers)

    data = extract_embedded_art(path) if embedded else path.read_bytes()
    if not data:
        raise ApiError(70, "Cover art not found")

    try:
        from PIL import Image

        with _decode_slots:
            img = Image.open(io.BytesIO(data))
            if img.format != "JPEG" and img.width * img.height > MAX_DECODE_PIXELS:
                # Too big to decode safely; JPEGs are fine because Pillow decodes
                # them at reduced size (draft mode) when making a thumbnail.
                return Response(data, media_type=_image_type(data), headers=headers)
            img.thumbnail((size, size), reducing_gap=2.0)
            if img.mode not in ("RGB", "L"):
                img = img.convert("RGB")
            buf = io.BytesIO()
            img.save(buf, "JPEG", quality=88)
        write_atomic(cache, buf.getvalue())
        return Response(buf.getvalue(), media_type="image/jpeg", headers=headers)
    except Exception:
        return Response(data, media_type=_image_type(data))


def _song_file(ctx, p) -> tuple:
    s = ctx.one("SELECT * FROM songs WHERE id = ?", (p.require("id"),))
    if not s:
        raise ApiError(70, "Song not found")
    path = ctx.cfg.music_dir / s["path"]
    if not path.is_file():
        raise ApiError(70, "File is missing on disk; try rescanning")
    return s, path


@endpoint("stream")
def stream(ctx, p):
    s, path = _song_file(ctx, p)
    fmt = (p.get("format") or "").lower()
    max_rate = p.int("maxBitRate", 0) or 0
    wants_transcode = fmt not in ("", "raw", s["suffix"]) or (
        max_rate and s["bitrate"] and s["bitrate"] > max_rate
    )
    if wants_transcode and shutil.which("ffmpeg"):
        return _transcode(path, fmt if fmt in ("mp3", "aac", "opus") else "mp3", max_rate or 192)
    return FileResponse(path, media_type=s["content_type"])


@endpoint("download")
def download(ctx, p):
    s, path = _song_file(ctx, p)
    return FileResponse(path, media_type=s["content_type"], filename=path.name)


class ClosingStreamingResponse(StreamingResponse):
    """A StreamingResponse that always closes its generator when it ends.

    When a client disconnects, Starlette stops iterating but leaves the async
    generator suspended, so its cleanup (stopping ffmpeg) wouldn't run until
    garbage collection, if ever. Closing it here makes cleanup immediate.
    """

    async def __call__(self, scope, receive, send):
        try:
            await super().__call__(scope, receive, send)
        finally:
            close = getattr(self.body_iterator, "aclose", None)
            if close is not None:
                await close()


def _transcode(path: Path, fmt: str, kbps: int) -> Response:
    """Convert on the fly (e.g. FLAC -> 128k MP3 over cellular).

    ffmpeg is started when the first bytes are sent and is always stopped when
    the stream ends for any reason, including the phone disconnecting
    mid-song (skipping, losing signal). Otherwise abandoned ffmpeg processes
    would pile up.
    """
    codec = {"mp3": ("libmp3lame", "mp3", "audio/mpeg"),
             "aac": ("aac", "adts", "audio/aac"),
             "opus": ("libopus", "ogg", "audio/ogg")}[fmt]
    cmd = [
        # Local files only (see videos.PROTOCOLS).
        "ffmpeg", "-v", "error", "-nostdin", "-protocol_whitelist", "file,pipe", "-i", str(path), "-map", "0:a:0", "-vn",
        "-c:a", codec[0], "-b:a", f"{kbps}k", "-f", codec[1], "pipe:1",
    ]
    procs: list = []  # exposed for tests

    async def chunks():
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
            stdin=asyncio.subprocess.DEVNULL,
        )
        procs.append(proc)
        try:
            while True:
                data = await proc.stdout.read(64 * 1024)
                if not data:
                    break
                yield data
        finally:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            # Reap the process even if this task is being cancelled.
            try:
                await asyncio.shield(proc.wait())
            except asyncio.CancelledError:
                pass

    response = ClosingStreamingResponse(chunks(), media_type=codec[2])
    response.ffmpeg_procs = procs
    return response


# --- things we don't support yet: answer politely so apps don't error ---

@endpoint("getLyrics")
def get_lyrics(ctx, p):
    return {"lyrics": {}}


@endpoint("getArtistInfo", "getArtistInfo2")
def get_artist_info(ctx, p):
    key = "artistInfo2" if p.get("_endpoint") == "getArtistInfo2" else "artistInfo"
    return {key: {"similarArtist": []}}


@endpoint("getAlbumInfo", "getAlbumInfo2")
def get_album_info(ctx, p):
    return {"albumInfo": {}}


@endpoint("getSimilarSongs", "getSimilarSongs2", "getTopSongs")
def get_similar(ctx, p):
    key = {"getSimilarSongs": "similarSongs", "getSimilarSongs2": "similarSongs2",
           "getTopSongs": "topSongs"}[p.get("_endpoint")]
    return {key: {"song": []}}


@endpoint("getNowPlaying")
def get_now_playing(ctx, p):
    return {"nowPlaying": {"entry": []}}


@endpoint("getPodcasts")
def get_podcasts(ctx, p):
    return {"podcasts": {"channel": []}}


@endpoint("getNewestPodcasts")
def get_newest_podcasts(ctx, p):
    return {"newestPodcasts": {"episode": []}}


@endpoint("getInternetRadioStations")
def get_radio(ctx, p):
    return {"internetRadioStations": {"internetRadioStation": []}}


@endpoint("getBookmarks")
def get_bookmarks(ctx, p):
    return {"bookmarks": {"bookmark": []}}


@endpoint("getShares")
def get_shares(ctx, p):
    return {"shares": {"share": []}}


@endpoint("getPlayQueue")
def get_play_queue(ctx, p):
    return {}


@endpoint("savePlayQueue")
def save_play_queue(ctx, p):
    return {}


# --------------------------------------------------------------------------
# Auth + routing
# --------------------------------------------------------------------------

def _check_auth(cfg: Config, p: Params) -> None:
    user = p.get("u")
    if p.get("apiKey"):
        raise ApiError(42, "API keys are not supported; use username and password")
    if user is None:
        raise ApiError(10, "Required parameter 'u' is missing")
    if not hmac.compare_digest(user.encode(), cfg.username.encode()):
        raise ApiError(40, "Wrong username or password")

    token, salt, password = p.get("t"), p.get("s"), p.get("p")
    if token and salt:
        expected = hashlib.md5((cfg.password + salt).encode()).hexdigest()
        if hmac.compare_digest(token.lower(), expected):
            return
    elif password is not None:
        if password.startswith("enc:"):
            try:
                password = bytes.fromhex(password[4:]).decode()
            except ValueError:
                raise ApiError(40, "Wrong username or password")
        if hmac.compare_digest(password.encode(), cfg.password.encode()):
            return
    else:
        raise ApiError(10, "Missing authentication parameters")
    raise ApiError(40, "Wrong username or password")


def make_router(cfg: Config, scanner: Scanner, guard: LoginGuard | None = None) -> APIRouter:
    router = APIRouter()
    guard = guard or LoginGuard()

    @router.api_route("/rest/{method}", methods=["GET", "POST", "HEAD"])
    async def handle(method: str, request: Request):
        items = list(request.query_params.multi_items())
        if request.method == "POST":
            ctype = request.headers.get("content-type", "")
            if "form" in ctype:
                form = await request.form()
                items += [(k, v) for k, v in form.multi_items() if isinstance(v, str)]
        name = method[:-5] if method.endswith(".view") else method
        items.append(("_endpoint", name))
        params = Params(items)

        handler = HANDLERS.get(name)
        ip = client_ip(request)
        wait = guard.blocked_for(ip)
        if wait:
            return render(params, error=ApiError(40, f"Too many wrong passwords. Try again in {minutes(wait)}."))
        # The OpenSubsonic spec says this one must work without logging in;
        # apps call it first to see what the server supports.
        if name == "getOpenSubsonicExtensions":
            return render(params, get_extensions(None, params))
        try:
            _check_auth(cfg, params)
        except ApiError as e:
            if e.code == 40:
                guard.failure(ip)
                log.warning("Failed login for user %r from %s", params.get("u"), ip)
            return render(params, error=e)
        guard.success(ip)
        if handler is None:
            return render(params, error=ApiError(0, f"'{name}' is not supported yet"))

        from starlette.concurrency import run_in_threadpool

        def run():
            ctx = Ctx(cfg, scanner)
            try:
                return handler(ctx, params)
            finally:
                ctx.close()

        try:
            result = await run_in_threadpool(run)
        except ApiError as e:
            return render(params, error=e)
        except Exception:
            log.exception("Error in %s", name)
            return render(params, error=ApiError(0, "Internal server error"))

        if isinstance(result, Response):
            return result
        return render(params, result or {})

    return router
