"""Walks the music folder, reads tags, and keeps the database in sync.

IDs are derived from file paths and names (not auto-increment numbers), so they
stay the same across rescans. That matters because phone apps remember songs by
ID for offline downloads and playlists.
"""

from __future__ import annotations

import hashlib
import re
from collections import Counter
import logging
import os
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

import mutagen

from . import db

log = logging.getLogger("homemedia.scanner")

CONTENT_TYPES = {
    "mp3": "audio/mpeg",
    "m4a": "audio/mp4",
    "m4b": "audio/mp4",
    "aac": "audio/aac",
    "flac": "audio/flac",
    "ogg": "audio/ogg",
    "oga": "audio/ogg",
    "opus": "audio/ogg",
    "wav": "audio/wav",
    "aif": "audio/aiff",
    "aiff": "audio/aiff",
}

COVER_NAMES = ("cover", "folder", "front", "album", "albumart")
COVER_EXTS = (".jpg", ".jpeg", ".png", ".webp")

UNKNOWN_ARTIST = "Unknown Artist"
VARIOUS_ARTISTS = "Various Artists"
DISC_DIR_RE = re.compile(r"^(cd|disc|disk)[ ._-]*\d+$", re.I)


def make_id(prefix: str, *parts: str) -> str:
    h = hashlib.sha1("\x00".join(p.lower() for p in parts).encode()).hexdigest()
    return f"{prefix}{h[:12]}"


def artist_id(name: str) -> str:
    return make_id("ar", name)


def album_id(album_artist: str, album: str, folder: str = "") -> str:
    # `folder` is only passed for auto-detected compilations, so two different
    # "Greatest Hits" compilations in different folders don't merge.
    if folder:
        return make_id("al", album_artist, album, folder)
    return make_id("al", album_artist, album)


def album_folder(relpath: str) -> str:
    """The folder that holds an album: the file's folder, or its parent for CD1/Disc 2 folders."""
    parent = Path(relpath).parent
    if DISC_DIR_RE.match(parent.name) and parent.parent != parent:
        parent = parent.parent
    return parent.as_posix()


def song_id(relpath: str) -> str:
    # Case-sensitive: two files differing only in case are different songs.
    return "tr" + hashlib.sha1(relpath.encode()).hexdigest()[:12]


def now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def sort_name(name: str) -> str:
    low = name.lower()
    for article in ("the ", "a ", "an "):
        if low.startswith(article) and len(name) > len(article):
            return name[len(article):]
    return name


def _first(tags, key: str) -> str | None:
    if not tags:
        return None
    try:
        val = tags.get(key)
    except (KeyError, ValueError):
        return None
    if not val:
        return None
    if isinstance(val, list):
        val = val[0]
    val = str(val).strip()
    return val or None


def _int_prefix(val: str | None) -> int | None:
    """'3/12' -> 3, '2001-05-01' -> 2001."""
    if not val:
        return None
    digits = ""
    for ch in val:
        if ch.isdigit():
            digits += ch
        elif digits:
            break
    return int(digits) if digits else None


def has_embedded_art(path: Path) -> bool:
    return extract_embedded_art(path) is not None


def extract_embedded_art(path: Path) -> bytes | None:
    """Return the raw bytes of the first embedded picture, or None."""
    try:
        f = mutagen.File(path)
    except Exception:
        return None
    if f is None:
        return None
    # FLAC
    pictures = getattr(f, "pictures", None)
    if pictures:
        return pictures[0].data
    tags = f.tags
    if tags is None:
        return None
    # MP3 (ID3)
    if hasattr(tags, "getall"):
        frames = tags.getall("APIC")
        if frames:
            return frames[0].data
    # MP4 / M4A
    try:
        covr = tags.get("covr")
    except Exception:
        covr = None
    if covr:
        return bytes(covr[0])
    # Ogg Vorbis / Opus
    try:
        blocks = tags.get("metadata_block_picture")
    except Exception:
        blocks = None
    if blocks:
        import base64
        from mutagen.flac import Picture

        try:
            return Picture(base64.b64decode(blocks[0])).data
        except Exception:
            return None
    return None


def find_cover_file(folder: Path) -> str | None:
    try:
        entries = os.listdir(folder)
    except OSError:
        return None
    by_lower = {e.lower(): e for e in entries}
    for name in COVER_NAMES:
        for ext in COVER_EXTS:
            if name + ext in by_lower:
                return str(folder / by_lower[name + ext])
    return None


def read_song(music_dir: Path, path: Path) -> dict | None:
    rel = path.relative_to(music_dir).as_posix()
    suffix = path.suffix.lower().lstrip(".")
    try:
        easy = mutagen.File(path, easy=True)
    except Exception as e:
        log.warning("Could not read %s: %s", rel, e)
        return None
    if easy is None:
        return None
    tags = easy.tags
    info = getattr(easy, "info", None)

    artist = _first(tags, "artist") or UNKNOWN_ARTIST
    album_artist_tag = _first(tags, "albumartist")
    album = _first(tags, "album") or path.parent.name or "Unknown Album"
    title = _first(tags, "title") or path.stem
    st = path.stat()

    bitrate = getattr(info, "bitrate", 0) or 0
    return {
        "id": song_id(rel),
        "path": rel,
        "mtime": st.st_mtime,
        "size": st.st_size,
        "title": title,
        # Final album grouping happens after the scan (see _assign_albums), because
        # compilations can only be detected by looking at all songs in a folder.
        "album_id": album_id(album_artist_tag or artist, album),
        "album_name": album,
        "album_artist_tag": album_artist_tag,
        "folder": album_folder(rel),
        "artist_id": artist_id(artist),
        "artist_name": artist,
        "track": _int_prefix(_first(tags, "tracknumber")),
        "disc": _int_prefix(_first(tags, "discnumber")),
        "year": _int_prefix(_first(tags, "date") or _first(tags, "year")),
        "genre": _first(tags, "genre"),
        "duration": int(round(getattr(info, "length", 0) or 0)),
        "bitrate": int(bitrate / 1000) if bitrate > 10000 else int(bitrate),
        "suffix": suffix,
        "content_type": CONTENT_TYPES.get(suffix, "application/octet-stream"),
        "has_art": 1 if has_embedded_art(path) else 0,
    }


BATCH = 200
SONG_UPSERT = """
                        INSERT INTO songs (id, path, mtime, size, title, album_id, album_name,
                            album_artist_tag, folder, artist_id, artist_name, track, disc, year,
                            genre, duration, bitrate, suffix, content_type, has_art, created)
                        VALUES (:id, :path, :mtime, :size, :title, :album_id, :album_name,
                            :album_artist_tag, :folder, :artist_id, :artist_name, :track, :disc,
                            :year, :genre, :duration, :bitrate, :suffix, :content_type, :has_art,
                            :created)
                        ON CONFLICT(id) DO UPDATE SET
                            mtime=excluded.mtime, size=excluded.size, title=excluded.title,
                            album_id=excluded.album_id, album_name=excluded.album_name,
                            album_artist_tag=excluded.album_artist_tag, folder=excluded.folder,
                            artist_id=excluded.artist_id, artist_name=excluded.artist_name,
                            track=excluded.track, disc=excluded.disc, year=excluded.year,
                            genre=excluded.genre, duration=excluded.duration,
                            bitrate=excluded.bitrate, suffix=excluded.suffix,
                            content_type=excluded.content_type, has_art=excluded.has_art
                        """


class Scanner:
    def __init__(self, music_dir: Path, db_path: Path):
        self.music_dir = music_dir
        self.db_path = db_path
        self.lock = threading.Lock()
        self.scanning = False
        self.count = 0
        self.last_scan: str | None = None

    def scan(self, full: bool = False) -> None:
        if not self.lock.acquire(blocking=False):
            return  # a scan is already running
        try:
            self.scanning = True
            self.count = 0
            started = time.time()
            self._scan(full)
            self.last_scan = now_iso()
            log.info("Scan finished in %.1fs (%d files)", time.time() - started, self.count)
        except Exception:
            log.exception("Scan failed")
        finally:
            self.scanning = False
            self.lock.release()

    def scan_in_background(self, full: bool = False) -> None:
        threading.Thread(target=self.scan, args=(full,), daemon=True).start()

    def _scan(self, full: bool) -> None:
        conn = db.connect(self.db_path)
        try:
            known = {r["path"]: r["mtime"] for r in conn.execute("SELECT path, mtime FROM songs")}
            seen: set[str] = set()
            created = now_iso()
            batch: list[dict] = []

            if not self.music_dir.is_dir():
                log.warning("Music folder %s does not exist", self.music_dir)
                return

            for root, dirs, files in os.walk(self.music_dir):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                for name in files:
                    if name.startswith("."):
                        continue
                    suffix = os.path.splitext(name)[1].lower().lstrip(".")
                    if suffix not in CONTENT_TYPES:
                        continue
                    path = Path(root) / name
                    rel = path.relative_to(self.music_dir).as_posix()
                    seen.add(rel)
                    self.count += 1
                    try:
                        mtime = path.stat().st_mtime
                    except OSError:
                        continue
                    if not full and rel in known and known[rel] == mtime:
                        continue
                    song = read_song(self.music_dir, path)
                    if song is None:
                        continue
                    # Tags are read with no database lock held; songs are saved in
                    # quick batches, so the music apps never wait on a scan.
                    batch.append({**song, "created": created})
                    if len(batch) >= BATCH:
                        self._save(conn, batch)

            self._save(conn, batch)
            if not seen and known:
                # A completely empty folder while the library has songs almost
                # always means the drive isn't connected. Keep the library.
                log.warning("No music found in %s, but the library has %d songs. Is the drive "
                            "connected? Keeping the library as it is.", self.music_dir, len(known))
                return
            removed = [p for p in known if p not in seen]
            for i in range(0, len(removed), 500):
                chunk = removed[i : i + 500]
                conn.execute(
                    f"DELETE FROM songs WHERE path IN ({','.join('?' * len(chunk))})", chunk
                )

            album_artists = self._assign_albums(conn)
            self._rebuild_albums_and_artists(conn, album_artists, created)
            conn.commit()
        finally:
            conn.close()

    @staticmethod
    def _save(conn, batch: list[dict]) -> None:
        if batch:
            conn.executemany(SONG_UPSERT, batch)
            conn.commit()
            batch.clear()

    def _assign_albums(self, conn) -> dict[str, str]:
        """Group songs into albums and return {album_id: album artist name}.

        Songs are grouped by album name within a folder. Inside a group:
          - songs with an "album artist" tag use it, and untagged songs borrow
            the group's most common tag;
          - if nothing is tagged and the songs have different artists, it's a
            compilation and the album artist becomes "Various Artists";
          - otherwise the (single) track artist is the album artist.
        """
        rows = conn.execute(
            "SELECT id, album_id, album_name, album_artist_tag, artist_name, folder FROM songs"
        ).fetchall()
        groups: dict[tuple, list] = {}
        for r in rows:
            groups.setdefault((r["folder"] or "", r["album_name"].lower()), []).append(r)

        album_artists: dict[str, str] = {}
        updates = []
        for (folder, _), songs in groups.items():
            tags = Counter(s["album_artist_tag"] for s in songs if s["album_artist_tag"])
            common_tag = tags.most_common(1)[0][0] if tags else None
            artists = {s["artist_name"].lower() for s in songs}
            for s in songs:
                folder_key = ""
                if s["album_artist_tag"]:
                    aa = s["album_artist_tag"]
                elif common_tag:
                    aa = common_tag
                elif len(artists) > 1:
                    aa, folder_key = VARIOUS_ARTISTS, folder
                else:
                    aa = s["artist_name"]
                aid = album_id(aa, s["album_name"], folder_key)
                album_artists[aid] = aa
                if aid != s["album_id"]:
                    updates.append((aid, s["id"]))
        conn.executemany("UPDATE songs SET album_id = ? WHERE id = ?", updates)
        return album_artists

    def _rebuild_albums_and_artists(self, conn, album_artists: dict[str, str], created: str) -> None:
        existing = {r["id"]: r["created"] for r in conn.execute("SELECT id, created FROM albums")}
        rows = conn.execute(
            """
            SELECT album_id, album_name, MAX(year) AS year, MAX(genre) AS genre,
                   MIN(path) AS first_path, MIN(folder) AS folder,
                   (SELECT s2.id FROM songs s2 WHERE s2.album_id = s.album_id AND s2.has_art = 1
                    ORDER BY s2.disc, s2.track LIMIT 1) AS cover_song
            FROM songs s GROUP BY album_id
            """
        ).fetchall()

        live_albums = set()
        artist_names: set[str] = set()
        for r in rows:
            aid = r["album_id"]
            live_albums.add(aid)
            aa_name = album_artists.get(aid, UNKNOWN_ARTIST)
            artist_names.add(aa_name)
            # Cover next to the songs first, then in the album folder (above CD1/CD2).
            cover_file = find_cover_file((self.music_dir / r["first_path"]).parent) or (
                find_cover_file(self.music_dir / r["folder"]) if r["folder"] else None
            )
            conn.execute(
                """
                INSERT INTO albums (id, name, artist_id, artist_name, year, genre,
                    cover_song, cover_file, created)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(id) DO UPDATE SET
                    name=excluded.name, artist_id=excluded.artist_id,
                    artist_name=excluded.artist_name, year=excluded.year, genre=excluded.genre,
                    cover_song=excluded.cover_song, cover_file=excluded.cover_file
                """,
                (
                    aid, r["album_name"], artist_id(aa_name), aa_name, r["year"], r["genre"],
                    r["cover_song"], cover_file,
                    existing.get(aid, created),
                ),
            )
        for aid in existing:
            if aid not in live_albums:
                conn.execute("DELETE FROM albums WHERE id = ?", (aid,))

        # Artists = album artists + track artists (so every song's artistId resolves).
        for r in conn.execute("SELECT DISTINCT artist_name FROM songs"):
            artist_names.add(r["artist_name"])
        conn.execute("DELETE FROM artists")
        conn.executemany(
            "INSERT OR IGNORE INTO artists (id, name, sort_name) VALUES (?, ?, ?)",
            [(artist_id(n), n, sort_name(n)) for n in artist_names],
        )
