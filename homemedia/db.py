"""SQLite database: schema and connection helper."""

from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS artists (
    id         TEXT PRIMARY KEY,
    name       TEXT NOT NULL,
    sort_name  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS albums (
    id          TEXT PRIMARY KEY,
    name        TEXT NOT NULL,
    artist_id   TEXT NOT NULL,
    artist_name TEXT NOT NULL,
    year        INTEGER,
    genre       TEXT,
    cover_song  TEXT,          -- song id whose embedded art we use
    cover_file  TEXT,          -- path to cover.jpg / folder.jpg, if any
    created     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS songs (
    id           TEXT PRIMARY KEY,
    path         TEXT NOT NULL UNIQUE,   -- relative to music_dir
    mtime        REAL NOT NULL,
    size         INTEGER NOT NULL,
    title        TEXT NOT NULL,
    album_id     TEXT NOT NULL,
    album_name   TEXT NOT NULL,
    album_artist_tag TEXT,               -- "album artist" tag as found in the file
    folder       TEXT,                   -- album folder (relative), used to spot compilations
    artist_id    TEXT NOT NULL,
    artist_name  TEXT NOT NULL,
    track        INTEGER,
    disc         INTEGER,
    year         INTEGER,
    genre        TEXT,
    duration     INTEGER,
    bitrate      INTEGER,
    suffix       TEXT NOT NULL,
    content_type TEXT NOT NULL,
    has_art      INTEGER NOT NULL DEFAULT 0,
    created      TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS songs_album  ON songs(album_id);
CREATE INDEX IF NOT EXISTS songs_artist ON songs(artist_id);

CREATE TABLE IF NOT EXISTS playlists (
    id       INTEGER PRIMARY KEY AUTOINCREMENT,
    name     TEXT NOT NULL,
    comment  TEXT,
    public   INTEGER NOT NULL DEFAULT 0,
    created  TEXT NOT NULL,
    changed  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS playlist_songs (
    playlist_id INTEGER NOT NULL REFERENCES playlists(id) ON DELETE CASCADE,
    position    INTEGER NOT NULL,
    song_id     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS stars (
    item_id  TEXT PRIMARY KEY,
    created  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS videos (
    id       TEXT PRIMARY KEY,
    path     TEXT NOT NULL UNIQUE,      -- relative to videos_dir
    mtime    REAL NOT NULL,
    size     INTEGER NOT NULL,
    kind     TEXT NOT NULL,             -- movie | episode | unknown
    title    TEXT,
    year     INTEGER,
    show     TEXT,
    season   INTEGER,
    episode  INTEGER,
    problem  TEXT,                      -- why Infuse may not recognise it, or NULL
    has_subs INTEGER NOT NULL DEFAULT 0,
    created  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS plays (
    song_id     TEXT PRIMARY KEY,
    count       INTEGER NOT NULL DEFAULT 0,
    last_played TEXT
);
"""


def connect(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


# Columns added after the first release: (table, column, type). Adding one forces a
# full music rescan so the new column gets filled in.
MIGRATIONS = [
    ("songs", "album_artist_tag", "TEXT"),
    ("songs", "folder", "TEXT"),
]


def init(path: Path) -> None:
    conn = connect(path)
    conn.executescript(SCHEMA)
    for table, column, ctype in MIGRATIONS:
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ctype}")
            conn.execute("UPDATE songs SET mtime = 0")
    conn.commit()
    conn.close()
