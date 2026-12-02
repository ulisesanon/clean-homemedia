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

-- ---------------------------------------------------------------- video app
CREATE TABLE IF NOT EXISTS profiles (
    id            TEXT PRIMARY KEY,
    name          TEXT NOT NULL,
    color         TEXT NOT NULL,
    kind          TEXT NOT NULL,          -- admin | member | kids
    password_hash TEXT,                   -- scrypt hash, never the password itself
    pin_hash      TEXT,
    settings      TEXT NOT NULL DEFAULT '{}',
    created       TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,          -- sha256 of the cookie value
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    created    REAL NOT NULL,
    expires    REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS app_settings (
    key   TEXT PRIMARY KEY,
    value TEXT
);

-- TMDB details for a movie (keyed by its video id) or a show (keyed by its show id).
CREATE TABLE IF NOT EXISTS metadata (
    item_id    TEXT PRIMARY KEY,
    query      TEXT NOT NULL,             -- what was searched for; refetch if it changes
    status     TEXT NOT NULL,             -- ok | not_found | error
    fetched    REAL NOT NULL,
    tmdb_id    INTEGER,
    imdb_id    TEXT,
    title      TEXT,
    year       INTEGER,
    overview   TEXT,
    runtime    INTEGER,                   -- seconds
    rating     TEXT,                      -- family | teen | adult | NULL (unknown)
    genres     TEXT,                      -- JSON list
    directors  TEXT,                      -- JSON list of {name, person}
    cast_list  TEXT,                      -- JSON list of {name, person}
    poster     TEXT,                      -- TMDB image paths
    backdrop   TEXT,
    logo       TEXT,
    colors     TEXT                       -- JSON {bg, fg, tint}
);

CREATE TABLE IF NOT EXISTS episode_meta (
    video_id TEXT PRIMARY KEY,
    title    TEXT,
    overview TEXT,
    runtime  INTEGER,
    still    TEXT
);

CREATE TABLE IF NOT EXISTS progress (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    video_id   TEXT NOT NULL,
    seconds    REAL NOT NULL DEFAULT 0,
    duration   REAL,
    watched    INTEGER NOT NULL DEFAULT 0,
    hidden     INTEGER NOT NULL DEFAULT 0,  -- removed from Continue watching
    updated    REAL NOT NULL,
    PRIMARY KEY (profile_id, video_id)
);

-- Ratings the admin set by hand (rating NULL = "not rated", hidden from kids).
CREATE TABLE IF NOT EXISTS rating_overrides (
    item_id TEXT PRIMARY KEY,
    rating  TEXT,
    set_at  REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS my_list (
    profile_id TEXT NOT NULL REFERENCES profiles(id) ON DELETE CASCADE,
    item_id    TEXT NOT NULL,
    added      REAL NOT NULL,
    PRIMARY KEY (profile_id, item_id)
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
# full rescan of that table's files so the new column gets filled in.
MIGRATIONS = [
    ("songs", "album_artist_tag", "TEXT"),
    ("songs", "folder", "TEXT"),
    ("videos", "duration", "REAL"),         # seconds, from ffprobe
    ("videos", "container", "TEXT"),
    ("videos", "vcodec", "TEXT"),
    ("videos", "acodec", "TEXT"),
    ("videos", "playable", "INTEGER"),      # 1 = the iPhone can play the file as it is
    ("videos", "width", "INTEGER"),
    ("videos", "height", "INTEGER"),
    ("videos", "hdr", "TEXT"),              # HDR10 | Dolby Vision | HLG | NULL (SDR)
    ("videos", "audio_label", "TEXT"),      # first audio track, e.g. "DTS-HD MA"
    ("videos", "audio_channels", "TEXT"),   # e.g. "5.1"
    ("videos", "audio_tracks", "TEXT"),     # JSON list, for the player
]


def init(path: Path) -> None:
    conn = connect(path)
    conn.executescript(SCHEMA)
    for table, column, ctype in MIGRATIONS:
        cols = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
        if column not in cols:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {ctype}")
            conn.execute(f"UPDATE {table} SET mtime = 0")
    conn.commit()
    conn.close()
