"""The nightly backup script (backup/backup.sh), run with stand-ins for
pg_dump and pg_restore so no database is needed.

The script is plain POSIX sh; it's run here with "sh" (dash on Debian/Ubuntu,
BusyBox in the backup container)."""

import os
import stat
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "backup" / "backup.sh"


@pytest.fixture
def fake_tools(tmp_path):
    """A pg_dump that writes a file (or fails), and a pg_restore that checks it."""
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    (bin_dir / "pg_dump").write_text(
        "#!/bin/sh\n"
        'for arg in "$@"; do case "$arg" in --file=*) out=${arg#--file=};; esac; done\n'
        '[ "${FAKE_DUMP_FAILS:-}" = 1 ] && exit 1\n'
        'printf "%s" "${FAKE_DUMP_CONTENT:-PGDMP good dump}" > "$out"\n'
    )
    (bin_dir / "pg_restore").write_text('#!/bin/sh\ngrep -q PGDMP "$2"\n')
    for tool in ("pg_dump", "pg_restore"):
        path = bin_dir / tool
        path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return bin_dir


def run(fake_tools, tmp_path, *args, env=None):
    environment = {
        **os.environ,
        "PATH": f"{fake_tools}:{os.environ['PATH']}",
        "BACKUP_DIR": str(tmp_path / "backups"),
        **(env or {}),
    }
    return subprocess.run(["sh", str(SCRIPT), *args], env=environment, capture_output=True, text=True)


def dumps(folder: Path) -> list[str]:
    return sorted(p.name for p in folder.glob("mediaserver-*.dump")) if folder.exists() else []


def test_once_makes_one_checked_backup(fake_tools, tmp_path):
    result = run(fake_tools, tmp_path, "once")
    assert result.returncode == 0, result.stdout + result.stderr
    names = dumps(tmp_path / "backups")
    assert len(names) == 1 and names[0].startswith("mediaserver-") and names[0].endswith(".dump")
    assert (tmp_path / "backups" / names[0]).read_text() == "PGDMP good dump"
    assert not list((tmp_path / "backups").glob(".*.part"))  # no temporary file left behind
    assert "saved" in result.stdout


def test_backups_at_the_same_time_keep_every_file(fake_tools, tmp_path):
    """Several runs at once (as separate processes, like separate containers):
    none may overwrite another's file, even when they finish in the same second."""
    environment = {**os.environ, "PATH": f"{fake_tools}:{os.environ['PATH']}", "BACKUP_DIR": str(tmp_path / "backups")}
    (tmp_path / "backups").mkdir()
    runs = [
        subprocess.Popen(["sh", str(SCRIPT), "once"], env=environment, stdout=subprocess.PIPE, text=True)
        for _ in range(4)
    ]
    outputs = [run.communicate()[0] for run in runs]
    assert all(run.returncode == 0 for run in runs), outputs
    names = dumps(tmp_path / "backups")
    assert len(names) == 4
    assert all(f"saved {tmp_path / 'backups' / name}" in "".join(outputs) for name in names)
    assert not list((tmp_path / "backups").glob(".*.part"))


def test_only_the_newest_14_are_kept(fake_tools, tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    old = [f"mediaserver-202601{day:02d}-033000.dump" for day in range(1, 17)]
    for name in old:
        (folder / name).write_text("PGDMP old")
    result = run(fake_tools, tmp_path, "once")
    assert result.returncode == 0, result.stdout + result.stderr
    kept = dumps(folder)
    assert len(kept) == 14
    assert old[:3] == [n for n in old if n not in kept]  # the three oldest went
    assert kept[-1] not in old  # the new one is there


def test_keep_setting_is_respected(fake_tools, tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    for day in range(1, 6):
        (folder / f"mediaserver-202601{day:02d}-033000.dump").write_text("PGDMP old")
    result = run(fake_tools, tmp_path, "once", env={"BACKUP_KEEP": "3"})
    assert result.returncode == 0
    assert len(dumps(folder)) == 3
    assert run(fake_tools, tmp_path, "once", env={"BACKUP_KEEP": "lots"}).returncode == 2


def test_a_failed_dump_leaves_old_backups_alone(fake_tools, tmp_path):
    folder = tmp_path / "backups"
    folder.mkdir()
    (folder / "mediaserver-20260101-033000.dump").write_text("PGDMP old")
    failed = run(fake_tools, tmp_path, "once", env={"FAKE_DUMP_FAILS": "1"})
    assert failed.returncode == 1
    assert "FAILED" in failed.stdout
    unreadable = run(fake_tools, tmp_path, "once", env={"FAKE_DUMP_CONTENT": "garbage"})
    assert unreadable.returncode == 1
    assert "can't be read back" in unreadable.stdout
    assert dumps(folder) == ["mediaserver-20260101-033000.dump"]
    assert not list(folder.glob(".*"))


def test_second_copy_only_onto_a_marked_drive(fake_tools, tmp_path):
    copy = tmp_path / "drive"
    copy.mkdir()
    # Unplugged drive (or not set up): the mount point exists but is empty.
    result = run(fake_tools, tmp_path, "once", env={"BACKUP_COPY_DIR": str(copy)})
    assert result.returncode == 0
    assert "no second copy" in result.stdout
    assert dumps(copy) == []
    # Set up: the marker file is there.
    (copy / ".media-server-backups").write_text("")
    for day in range(1, 16):
        (copy / f"mediaserver-202601{day:02d}-033000.dump").write_text("PGDMP old")
    result = run(fake_tools, tmp_path, "once", env={"BACKUP_COPY_DIR": str(copy)})
    assert result.returncode == 0, result.stdout
    assert "second copy saved" in result.stdout
    assert len(dumps(copy)) == 14
    new_copy = [n for n in dumps(copy) if not n.startswith("mediaserver-202601")]
    assert len(new_copy) == 1 and new_copy[0] in dumps(tmp_path / "backups")


def test_nightly_refuses_a_bad_time_and_needs_a_mode(fake_tools, tmp_path):
    assert run(fake_tools, tmp_path, "nightly", env={"BACKUP_TIME": "3am"}).returncode == 2
    assert run(fake_tools, tmp_path).returncode == 2
    assert run(fake_tools, tmp_path, "sometimes").returncode == 2
