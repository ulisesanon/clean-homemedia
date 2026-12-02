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

    @property
    def db_path(self) -> Path:
        return self.data_dir / "homemedia.db"

    @property
    def cache_dir(self) -> Path:
        return self.data_dir / "cache"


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
    )
    cfg.data_dir.mkdir(parents=True, exist_ok=True)
    cfg.cache_dir.mkdir(parents=True, exist_ok=True)
    return cfg
