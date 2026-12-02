"""Nightly backup of homemedia's own data (not your media files).

Copies the database (playlists, favourites, play counts, profiles once they
exist) and the settings file into <data_dir>/backups, keeping the newest 14.
Uses SQLite's backup API, so it's safe while the server is running.

    python -m homemedia.backup          # run a backup now
    python -m homemedia.backup --list   # show existing backups

To restore, see "Restore a backup" in docs/SECURITY.md.
"""

from __future__ import annotations

import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from . import config

KEEP = 14


def backup_dir(cfg: config.Config) -> Path:
    d = cfg.data_dir / "backups"
    d.mkdir(parents=True, exist_ok=True)
    os.chmod(d, 0o700)
    return d


def run(cfg: config.Config, config_path: str | None = None, keep: int = KEEP) -> Path:
    dest_dir = backup_dir(cfg)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = dest_dir / f"homemedia-{stamp}.db"

    src = sqlite3.connect(cfg.db_path)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    os.chmod(dest, 0o600)

    if config_path and Path(config_path).is_file():
        conf_copy = dest_dir / f"config-{stamp}.toml"
        shutil.copyfile(config_path, conf_copy)
        os.chmod(conf_copy, 0o600)

    for pattern in ("homemedia-*.db", "config-*.toml"):
        for old in sorted(dest_dir.glob(pattern))[:-keep]:
            old.unlink()
    return dest


def main(argv: list[str]) -> int:
    path = os.environ.get("HOMEMEDIA_CONFIG", config.DEFAULT_PATH)
    cfg = config.load(path)
    if "--list" in argv:
        for f in sorted(backup_dir(cfg).glob("homemedia-*.db")):
            print(f)
        return 0
    print(f"Backed up to {run(cfg, path)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
