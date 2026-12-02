"""tools/homemedia-restic: the nightly copy of homemedia's backups to a USB drive.

A fake `restic` records how it was called, so these run without restic or a drive.
"""

import os
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "tools" / "homemedia-restic"


@pytest.fixture
def setup(tmp_path):
    log = tmp_path / "calls.log"
    fake = tmp_path / "restic"
    fake.write_text(f'#!/usr/bin/env bash\necho "$RESTIC_REPOSITORY|$RESTIC_PASSWORD|$RESTIC_CACHE_DIR|$*" >> {log}\n')
    fake.chmod(0o755)
    repo = tmp_path / "usb" / "homemedia-restic"
    repo.mkdir(parents=True)
    env = tmp_path / "etc" / "restic.env"
    env.parent.mkdir()
    env.write_text(f"RESTIC_REPOSITORY={repo}\nRESTIC_PASSWORD=pa55+word/=\n")
    env.chmod(0o600)
    have = [tmp_path / "var" / "backups", tmp_path / "etc"]
    have[0].mkdir(parents=True)
    (have[0] / "homemedia-20261202-033000.db").write_bytes(b"db")
    missing = tmp_path / "var" / "radarr" / "Backups"
    paths = " ".join(str(p) for p in [*have, missing])

    def run(*args, **extra):
        e = {**os.environ, "RESTIC": str(fake), "HOMEMEDIA_RESTIC_ENV": str(env),
             "HOMEMEDIA_RESTIC_PATHS": paths, **extra}
        r = subprocess.run(["bash", str(SCRIPT), *args], env=e, capture_output=True, text=True)
        calls = log.read_text().splitlines() if log.exists() else []
        return r, calls

    return run, repo, env, have, missing


def test_backup_skips_missing_folders_and_keeps_history(setup):
    run, repo, env, have, missing = setup
    r, calls = run("backup", CACHE_DIRECTORY="/var/cache/homemedia-restic")
    assert r.returncode == 0, r.stderr
    backup, forget = calls
    assert backup.startswith(f"{repo}|pa55+word/=|/var/cache/homemedia-restic|backup --tag homemedia")
    assert f"--exclude {env}" in backup                     # the password file never goes in the backup
    assert all(str(p) in backup for p in have) and str(missing) not in backup
    assert forget.endswith("forget --tag homemedia --keep-daily 14 --keep-weekly 8 --keep-monthly 12 --prune")


def test_unplugged_drive_stops_without_writing(setup):
    run, repo, *_ = setup
    repo.rmdir()
    r, calls = run("backup")
    assert r.returncode == 1 and "isn't connected" in r.stderr and calls == []
    assert not repo.exists()


def test_check_snapshots_restore(setup, tmp_path):
    run, *_ = setup
    assert run("check")[1][-1].endswith("|check")
    assert run("snapshots")[1][-1].endswith("|snapshots")
    r, calls = run("restore")
    assert r.returncode == 1 and "Where to?" in r.stderr
    r, calls = run("restore", str(tmp_path / "out"))
    assert r.returncode == 0 and calls[-1].endswith(f"restore latest --target {tmp_path / 'out'}")
    assert run("dance")[0].returncode == 2


def test_missing_settings_file(setup, tmp_path):
    run, repo, env, *_ = setup
    env.unlink()
    r, _ = run("backup")
    assert r.returncode == 1 and "setup-usb-backup.sh" in r.stderr
    env.write_text("RESTIC_REPOSITORY=/x\n")
    assert "incomplete" in run("backup")[0].stderr


def test_setup_script_is_local_only():
    text = (ROOT / "setup-usb-backup.sh").read_text().lower()
    for word in ("s3", "b2", "sftp", "rclone", "backblaze", "aws_"):
        assert word not in text.replace("rest-server", ""), word
    assert "privatenetwork=yes" in text            # the backup job can't reach any network
    assert "chmod 600" in text and "umask 077" in text
    assert "erase" in text                         # never formats without an explicit yes


def test_backup_needs_homemedia_database_backup(setup):
    run, repo, env, have, missing = setup
    for f in have[0].glob("*.db"):
        f.unlink()
    r, calls = run("backup")
    assert r.returncode == 1 and "No homemedia database backup" in r.stderr and calls == []
    have[0].rmdir()
    r, calls = run("backup")
    assert r.returncode == 1 and calls == []


def test_restore_a_chosen_snapshot(setup, tmp_path):
    run, *_ = setup
    r, calls = run("restore", str(tmp_path / "out"), "3f9c2a1b")
    assert r.returncode == 0 and calls[-1].endswith(f"restore 3f9c2a1b --target {tmp_path / 'out'}")
    r, _ = run("restore", str(tmp_path / "out"), "--delete")
    assert r.returncode == 1 and "snapshot ID" in r.stderr
