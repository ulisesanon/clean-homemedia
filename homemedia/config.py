"""Loads settings from a TOML file (default: /etc/homemedia/config.toml)."""

from __future__ import annotations

import os
import tomllib
from dataclasses import dataclass
from pathlib import Path

DEFAULT_PATH = "/etc/homemedia/config.toml"


@dataclass
class Config:
    music_dir: Path
    videos_dir: Path
    data_dir: Path
    username: str
    password: str
    host: str = "0.0.0.0"
    port: int = 4533
    scan_interval_minutes: int = 15
    server_name: str = "homemedia"
    # TMDB key (v3 "API key" or v4 "read access token"). Only ever set in the
    # settings file on the server; never commit it.
    tmdb_api_key: str = ""
    tmdb_language: str = "en-US"
    # Extra folder (e.g. on the external drive) that nightly backups are also copied to.
    backup_copy_dir: Path | None = None

    @property
    def db_path(self) -> Path:
        return self.data_dir / "homemedia.db"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"

    def __repr__(self) -> str:  # never print passwords or keys in logs or errors
        return f"Config(music_dir={self.music_dir!r}, videos_dir={self.videos_dir!r}, data_dir={self.data_dir!r})"


def load(path: str | None = None) -> Config:
    path = path or os.environ.get("HOMEMEDIA_CONFIG", DEFAULT_PATH)
    with open(path, "rb") as f:
        raw = tomllib.load(f)
    music_dir = Path(raw["music_dir"]).expanduser()
    cfg = Config(
        music_dir=music_dir,
        # Older config files have no videos_dir; default to a "videos" folder next to "music".
        videos_dir=Path(raw.get("videos_dir", music_dir.parent / "videos")).expanduser(),
        data_dir=Path(raw.get("data_dir", "/var/lib/homemedia")).expanduser(),
        username=raw["username"],
        password=raw["password"],
        host=raw.get("host", "0.0.0.0"),
        port=int(raw.get("port", 4533)),
        scan_interval_minutes=int(raw.get("scan_interval_minutes", 15)),
        server_name=raw.get("server_name", "homemedia"),
        tmdb_api_key=str(raw.get("tmdb_api_key", "")).strip(),
        tmdb_language=raw.get("tmdb_language", "en-US"),
        backup_copy_dir=Path(raw["backup_copy_dir"]).expanduser() if raw.get("backup_copy_dir") else None,
    )
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    cfg.cache_dir.mkdir(parents=True, exist_ok=True)
    return cfg
