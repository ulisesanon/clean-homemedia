"""External drive helpers used by install.sh, and backups copied to the drive."""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

from homemedia import backup, drive
from homemedia.config import Config

GB = 1024**3

LSBLK = {"blockdevices": [
    # The laptop's own SSD: never offered.
    {"name": "nvme0n1", "path": "/dev/nvme0n1", "type": "disk", "tran": "nvme", "size": 512 * GB, "children": [
        {"name": "nvme0n1p2", "path": "/dev/nvme0n1p2", "type": "part", "size": 500 * GB, "fstype": "ext4",
         "mountpoint": "/"}]},
    # A USB drive with one exFAT partition, opened by the desktop.
    {"name": "sda", "path": "/dev/sda", "type": "disk", "tran": "usb", "size": 2000 * GB, "model": "My Passport ",
     "children": [{"name": "sda1", "path": "/dev/sda1", "type": "part", "size": 2000 * GB, "fstype": "exfat",
                   "label": "Movies", "uuid": "1234-ABCD", "mountpoint": "/media/me/Movies"}]},
    # A blank USB disk with no partitions.
    {"name": "sdb", "path": "/dev/sdb", "type": "disk", "tran": "usb", "size": 1000 * GB, "model": "Blank"},
    # A small USB stick: ignored.
    {"name": "sdc", "path": "/dev/sdc", "type": "disk", "tran": "usb", "size": 4 * GB, "children": [
        {"name": "sdc1", "path": "/dev/sdc1", "type": "part", "size": 4 * GB, "fstype": "vfat"}]},
    # A USB disk the system boots from: never offered.
    {"name": "sdd", "path": "/dev/sdd", "type": "disk", "tran": "usb", "size": 256 * GB, "children": [
        {"name": "sdd1", "path": "/dev/sdd1", "type": "part", "size": 256 * GB, "fstype": "ext4",
         "mountpoint": "/boot"}]},
]}


def test_finds_usb_drives_only():
    found = drive.candidates(LSBLK)
    assert [f["path"] for f in found] == ["/dev/sda1", "/dev/sdb"]
    assert found[0] == {"path": "/dev/sda1", "size": "2.1 TB", "fstype": "exfat", "label": "Movies",
                        "uuid": "1234-ABCD", "mountpoint": "/media/me/Movies", "model": "My Passport"}
    assert found[1]["fstype"] == ""
    assert drive.candidates({}) == []


def test_usable_formats():
    assert drive.usable("ext4") and drive.usable("exfat") and drive.usable("ntfs")
    assert not drive.usable("") and not drive.usable("apfs") and not drive.usable("hfsplus")


def test_fstab_lines():
    line = drive.fstab_line("0b5c-4e1f-aa", "ext4", "/mnt/homemedia-drive", 1000, 997)
    assert line.startswith("UUID=0b5c-4e1f-aa /mnt/homemedia-drive ext4 ")
    assert "nofail" in line and "uid=" not in line and line.endswith("# homemedia-drive")
    line = drive.fstab_line("1234-ABCD", "exfat", "/mnt/homemedia-drive", 1000, 997)
    assert "exfat nofail,x-systemd.device-timeout=10s,noatime,uid=1000,gid=997,dmask=0007,fmask=0117" in line
    assert " ntfs3 " in drive.fstab_line("ABCD", "ntfs", "/mnt/d", 1, 2)
    for bad in [("", "ext4", "/mnt/d"), ("1234; rm -rf /", "ext4", "/mnt/d"), ("1234", "apfs", "/mnt/d"),
                ("1234", "ext4", "relative"), ("1234", "ext4", "/mnt/with space")]:
        with pytest.raises(ValueError):
            drive.fstab_line(*bad, 1, 2)


def test_set_config():
    text = 'music_dir = "/srv/media/music"\n# tmdb_api_key = ""   # paste your key\n'
    out = drive.set_config(text, "tmdb_api_key", 'abc"123')
    assert 'tmdb_api_key = "abc\\"123"' in out and "# tmdb" not in out and out.startswith("music_dir")
    out = drive.set_config(out, "backup_copy_dir", "/mnt/homemedia-drive/homemedia-backups")
    assert out.endswith('backup_copy_dir = "/mnt/homemedia-drive/homemedia-backups"\n')
    import tomllib
    assert tomllib.loads(out)["tmdb_api_key"] == 'abc"123'
    with pytest.raises(ValueError):
        drive.set_config(text, "bad key", "x")


def test_set_config_reads_secret_from_stdin(tmp_path):
    conf = tmp_path / "config.toml"
    conf.write_text('username = "me"\n')
    # Runs the way install.sh does: system python, no extra packages needed.
    root = Path(__file__).parent.parent
    subprocess.run([sys.executable, "-m", "homemedia.drive", "set-config", str(conf), "tmdb_api_key", "-"],
                   input="placeholder-key\n", text=True, check=True, cwd=tmp_path,
                   env={**os.environ, "PYTHONPATH": str(root)})
    assert conf.read_text() == 'username = "me"\ntmdb_api_key = "placeholder-key"\n'


def _cfg(tmp_path, copy_dir):
    cfg = Config(music_dir=tmp_path, videos_dir=tmp_path, data_dir=tmp_path / "data", username="u", password="p",
                 backup_copy_dir=copy_dir)
    cfg.data_dir.mkdir()
    sqlite3.connect(cfg.db_path).execute("CREATE TABLE t (x)").connection.close()
    return cfg


def test_backups_are_copied_to_the_drive(tmp_path):
    drive_dir = tmp_path / "drive" / "homemedia-backups"
    drive_dir.mkdir(parents=True)
    cfg = _cfg(tmp_path, drive_dir)
    conf = tmp_path / "config.toml"
    conf.write_text("x = 1\n")
    for old in ("20250101-000000", "20250102-000000"):  # two older backups already on the drive
        (drive_dir / f"homemedia-{old}.db").write_text("old")
    made = backup.run(cfg, str(conf), keep=2)
    copies = sorted(drive_dir.glob("homemedia-*.db"))
    assert [c.name for c in copies] == ["homemedia-20250102-000000.db", made.name]  # newest 2 kept
    assert sqlite3.connect(copies[-1]).execute("SELECT name FROM sqlite_master").fetchone()[0] == "t"
    assert len(list(drive_dir.glob("config-*.toml"))) == 1
    assert oct(copies[-1].stat().st_mode & 0o777) == "0o600"
    assert not list(drive_dir.glob("*.part"))


def test_backup_still_works_when_drive_is_unplugged(tmp_path, capsys):
    missing = tmp_path / "drive" / "homemedia-backups"
    cfg = _cfg(tmp_path, missing)
    dest = backup.run(cfg)
    assert dest.is_file()
    assert not missing.exists() and not missing.parent.exists()  # nothing written to the laptop instead
    assert "is the drive connected" in capsys.readouterr().err


def test_installer_syntax():
    root = Path(__file__).parent.parent
    subprocess.run(["bash", "-n", str(root / "install.sh")], check=True)
    text = (root / "install.sh").read_text()
    assert "nofail" in text or "homemedia.drive fstab" in text
    assert "ERASE" in text  # never formats without an explicit yes


def test_list_line_keeps_empty_fields_in_place():
    found = drive.candidates(LSBLK)
    blank = drive.list_line(found[1])
    assert blank.split("|") == ["/dev/sdb", "1.1 TB", "", "", "", "Blank", ""]
    odd = drive.list_line({**found[0], "label": "My|Disk\tA"})
    assert odd.split("|")[3] == "My Disk A" and odd.split("|")[6] == "/media/me/Movies"


def test_fstab_tag():
    assert drive.fstab_line("AB-12", "ext4", "/mnt/homemedia-backup", 0, 0, "homemedia-backup").endswith(
        "# homemedia-backup")
    with pytest.raises(ValueError):
        drive.fstab_line("AB-12", "ext4", "/mnt/x", 0, 0, "bad tag!")


def test_config_command_prints_folders(tmp_path, monkeypatch, capsys):
    from homemedia import config
    conf = tmp_path / "config.toml"
    conf.write_text(f'music_dir = "{tmp_path}/media/music"\nvideos_dir = "/mnt/drive/videos"\n'
                    f'data_dir = "{tmp_path}/data"\nusername = "u"\npassword = "pw-HIDDEN"\n')
    monkeypatch.setenv("HOMEMEDIA_CONFIG", str(conf))
    assert config.main(["videos_dir"]) == 0
    assert config.main(["inbox_dir"]) == 0     # defaults to a folder next to the videos
    assert capsys.readouterr().out.splitlines() == ["/mnt/drive/videos", "/mnt/drive/inbox"]
    assert config.main(["password"]) == 2      # never prints secrets
    assert "pw-HIDDEN" not in capsys.readouterr().out
    assert not (tmp_path / "data").exists()    # reading a setting creates nothing
    conf.write_text(conf.read_text() + 'inbox_dir = "/srv/rips"\n')
    config.main(["inbox_dir"])
    assert capsys.readouterr().out.strip() == "/srv/rips"


MOUNTINFO = """\
22 1 259:2 / / rw,relatime shared:1 - ext4 /dev/nvme0n1p2 rw
30 22 8:1 / /mnt/homemedia-drive rw,noatime shared:5 - exfat /dev/sda1 rw,uid=1000,gid=998
31 22 8:1 /videos /srv/media/videos rw,noatime shared:5 - exfat /dev/sda1 rw,uid=1000,gid=998
32 22 8:17 / /mnt/my\\040backup rw - ext4 /dev/sdb1 rw
33 22 8:33 / /mnt/old rw - fuseblk /dev/sdc1 rw
"""


def test_which_drives_keep_permissions():
    assert drive.fs_type("/srv/media/videos/Movies", MOUNTINFO) == "exfat"     # through the bind mount
    assert drive.fs_type("/srv/media/inbox", MOUNTINFO) == "ext4"              # laptop disk
    assert drive.fs_type("/srv/media/videos2", MOUNTINFO) == "ext4"            # not fooled by a prefix
    assert drive.fs_type("/mnt/my backup/restic", MOUNTINFO) == "ext4"         # spaces in mount points
    assert not drive.owners_supported("/mnt/homemedia-drive/videos", MOUNTINFO)
    assert not drive.owners_supported("/mnt/old/x", MOUNTINFO)                  # NTFS via ntfs-3g
    assert drive.owners_supported("/srv/media/inbox/movies", MOUNTINFO)


def test_owners_ok_command_runs(tmp_path):
    root = Path(__file__).parent.parent
    r = subprocess.run([sys.executable, "-m", "homemedia.drive", "owners-ok", str(tmp_path)], cwd=tmp_path,
                       env={**os.environ, "PYTHONPATH": str(root)})
    assert r.returncode in (0, 1)


def test_installers_share_the_media_group():
    root = Path(__file__).parent.parent
    install = (root / "install.sh").read_text()
    assert "groupadd --system media" in install
    assert 'DRIVE_GID="$(getent group media' in install          # foreign drives mounted for the media group
    arr = (root / "install-arr.sh").read_text()
    assert "owners-ok" in arr and "chgrp -R" in arr                # only where the drive supports it
