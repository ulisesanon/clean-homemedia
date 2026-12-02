"""Nightly backup of homemedia's own data (not your media files).

Copies the database (playlists, favourites, play counts, profiles, watch
progress) and the settings file into <data_dir>/backups, keeping the newest 14.
If `backup_copy_dir` is set (the installer sets it when you use an external
drive), each backup is also copied there, so one failed drive can't lose
everything. Uses SQLite's backup API, so it's safe while the server is running.

    python -m homemedia.backup          # run a backup now
    python -m homemedia.backup --list   # show existing backups

To restore, see "Restore a backup" in docs/SECURITY.md.
"""

from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

from . import config

KEEP = 14
log = logging.getLogger("homemedia.backup")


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

    _prune(dest_dir, keep)
    if cfg.backup_copy_dir:
        copy_to(cfg.backup_copy_dir, dest_dir, stamp, keep)
    return dest


def _prune(folder: Path, keep: int) -> None:
    for pattern in ("homemedia-*.db", "config-*.toml"):
        for old in sorted(folder.glob(pattern))[:-keep]:
            old.unlink()


def copy_to(target: Path, src_dir: Path, stamp: str, keep: int = KEEP) -> bool:
    """Copy one backup to a second place (e.g. the external drive). Never fails the backup."""
    try:
        # The installer creates this folder on the drive. If it's missing, the drive
        # isn't connected: don't create it, or the copy would land on the laptop's own disk.
        if not target.is_dir():
            raise OSError("the folder isn't there (is the drive connected?)")
        if not _keeps_permissions(target):
            # exFAT/NTFS/FAT drives can't keep these files private: everything on
            # them is readable by the whole "media" group (Radarr, Sonarr...), and
            # the settings copy holds passwords and keys. Use the encrypted USB
            # backup (setup-usb-backup.sh) for these drives instead.
            raise OSError("this drive's format (exFAT/NTFS/FAT) can't keep backups private; "
                          "use the encrypted USB backup instead (setup-usb-backup.sh)")
        for name in (f"homemedia-{stamp}.db", f"config-{stamp}.toml"):
            if (src_dir / name).is_file():
                tmp = target / (name + ".part")
                try:
                    shutil.copyfile(src_dir / name, tmp)
                    try:
                        os.chmod(tmp, 0o600)
                    except PermissionError:
                        pass  # permissions come from the drive itself; never fail the copy for it
                    tmp.replace(target / name)
                finally:
                    tmp.unlink(missing_ok=True)  # never leave a half-copied file behind
        _prune(target, keep)
        return True
    except OSError as e:
        log.warning("Couldn't copy the backup to %s: %s", target, e)
        print(f"Warning: couldn't copy the backup to {target}: {e}", file=sys.stderr)
        return False


def _keeps_permissions(folder: Path) -> bool:
    from .drive import owners_supported
    try:
        with open("/proc/self/mountinfo") as f:
            return owners_supported(os.path.realpath(folder), f.read())
    except OSError:
        return True  # not Linux (or no /proc): assume a normal drive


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
