"""Helpers the installer uses to set up an external (USB) drive for videos.

Only the Python standard library is used, so the installer can run this with
the system's python3 before anything else is installed:

    python3 -m homemedia.drive list
        One line per USB drive: path|size|format|label|UUID|model|mounted at
        ("|"-separated, so empty fields like a missing label stay in place).
    python3 -m homemedia.drive fstab <uuid> <format> <mount point> <uid> <gid> [tag]
        The /etc/fstab line that mounts the drive at the same place on every boot.
        The tag (default homemedia-drive) marks the line as homemedia's.
    python3 -m homemedia.drive safe-to-erase <device>
        Exit code 0 only if <device> is still one of the USB drives `list` offers
        (checked again right before formatting, so nothing else can be erased).
    python3 -m homemedia.drive owners-ok <folder>
        Exit code 0 if the drive holding <folder> keeps Linux owners and permissions
        (ext4 etc.), 1 if it doesn't (exFAT, NTFS, FAT: set when mounting instead).
    python3 -m homemedia.drive set-config <config.toml> <key> <value>
        Set a text setting in the settings file, keeping everything else as it is.
        A value of "-" is read from standard input instead (for secrets such as
        the TMDB key, so they never appear in the list of running programs).

The drive is mounted with `nofail`, so the laptop still starts normally if
it's unplugged, and the server just sees an empty folder (which never wipes
the library; see the scanner).
"""

from __future__ import annotations

import json
import re
import subprocess
import sys

# Formats that keep Linux file permissions.
NATIVE = {"ext4", "ext3", "ext2", "xfs", "btrfs"}
# Formats from Windows/Mac drives that Linux can use, with ownership set when mounting.
FOREIGN = {"exfat": "exfat", "vfat": "vfat", "ntfs": "ntfs3"}
MIN_SIZE = 8 * 1024**3  # ignore USB sticks smaller than 8 GB (installers, keys)
SYSTEM_MOUNTS = {"/", "/boot", "/boot/efi", "/home", "/var", "[SWAP]"}


def lsblk() -> dict:
    out = subprocess.run(
        ["lsblk", "--json", "--bytes", "-o", "NAME,PATH,TYPE,TRAN,SIZE,FSTYPE,LABEL,UUID,MOUNTPOINT,MODEL"],
        capture_output=True, text=True, check=True,
    ).stdout
    return json.loads(out)


def candidates(tree: dict) -> list[dict]:
    """USB drives (or their partitions) that could hold the videos."""
    found = []
    for disk in tree.get("blockdevices") or []:
        if disk.get("type") != "disk" or disk.get("tran") != "usb":
            continue
        parts = disk.get("children") or []
        if _mounts_below(disk) & SYSTEM_MOUNTS:
            # The system runs from this drive, possibly several layers down
            # (an encrypted or LVM volume inside a partition): never offer it.
            continue
        options = [p for p in parts if p.get("type") == "part"] or [disk]
        for p in options:
            if int(p.get("size") or 0) < MIN_SIZE:
                continue
            found.append({
                "path": p.get("path") or f"/dev/{p['name']}",
                "size": human_size(int(p.get("size") or 0)),
                "fstype": p.get("fstype") or "",
                "label": p.get("label") or "",
                "uuid": p.get("uuid") or "",
                "mountpoint": p.get("mountpoint") or "",
                "model": (disk.get("model") or "USB drive").strip(),
            })
    return found


def _mounts_below(device: dict) -> set:
    """Mount points of a device and everything inside it, at any depth."""
    found = {device.get("mountpoint")}
    for child in device.get("children") or []:
        found |= _mounts_below(child)
    return found


def is_candidate(tree: dict, path: str) -> bool:
    """Re-check, right before erasing, that `path` is still a safe USB drive."""
    return any(c["path"] == path for c in candidates(tree))


def human_size(n: int) -> str:
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if n < 1000 or unit == "TB":
            return f"{n:.0f} {unit}" if unit in ("B", "KB") else f"{n:.1f} {unit}"
        n /= 1000
    return str(n)


def usable(fstype: str) -> bool:
    return fstype in NATIVE or fstype in FOREIGN


def list_line(c: dict) -> str:
    fields = [c["path"], c["size"], c["fstype"], c["label"], c["uuid"], c["model"], c["mountpoint"]]
    return "|".join(re.sub(r"[|\r\n\t]", " ", f) for f in fields)


def fstab_line(uuid: str, fstype: str, mountpoint: str, uid: int, gid: int, tag: str = "homemedia-drive") -> str:
    if not re.fullmatch(r"[a-z-]+", tag):
        raise ValueError("Bad tag.")
    if not re.fullmatch(r"[0-9A-Fa-f-]+", uuid or ""):
        raise ValueError("The drive has no usable ID (UUID).")
    if not mountpoint.startswith("/") or any(c.isspace() for c in mountpoint):
        raise ValueError("Bad mount point.")
    # nofail: still start normally when the drive is unplugged.
    opts = ["nofail", "x-systemd.device-timeout=10s", "noatime"]
    if fstype in NATIVE:
        kind = fstype
    elif fstype in FOREIGN:
        kind = FOREIGN[fstype]
        # These formats have no owners: the login user owns everything, and the
        # homemedia group may read videos and write its backups.
        opts += [f"uid={int(uid)}", f"gid={int(gid)}", "dmask=0007", "fmask=0117"]
    else:
        raise ValueError(f"Linux can't use drives formatted as {fstype or 'nothing'}.")
    return f"UUID={uuid} {mountpoint} {kind} {','.join(opts)} 0 2  # {tag}"


NO_OWNERS = {"exfat", "vfat", "msdos", "ntfs", "ntfs3", "fuseblk"}


def _unescape(field: str) -> str:
    return re.sub(r"\\([0-7]{3})", lambda m: chr(int(m.group(1), 8)), field)


def fs_type(path: str, mountinfo: str) -> str:
    """The filesystem type holding `path`, from the text of /proc/self/mountinfo."""
    best, kind = "", ""
    for line in mountinfo.splitlines():
        left, _, right = line.partition(" - ")
        fields = left.split()
        if len(fields) < 5 or not right:
            continue
        mount = _unescape(fields[4])
        prefix = mount.rstrip("/") + "/"
        if (path == mount or path.startswith(prefix) or mount == "/") and len(mount) >= len(best):
            best, kind = mount, right.split()[0]
    return kind


def owners_supported(path: str, mountinfo: str) -> bool:
    return fs_type(path, mountinfo) not in NO_OWNERS


def set_config(text: str, key: str, value: str) -> str:
    if not re.fullmatch(r"[a-z_]+", key):
        raise ValueError("Bad key.")
    line = f"{key} = {json.dumps(value)}"
    pattern = re.compile(rf"^#?\s*{key}\s*=.*$", re.M)
    if pattern.search(text):
        return pattern.sub(line.replace("\\", "\\\\"), text, count=1)
    return text.rstrip("\n") + "\n" + line + "\n"


def main(argv: list[str]) -> int:
    cmd = argv[0] if argv else ""
    try:
        if cmd == "list":
            for c in candidates(lsblk()):
                print(list_line(c))
        elif cmd == "fstab" and len(argv) in (6, 7):
            print(fstab_line(argv[1], argv[2], argv[3], int(argv[4]), int(argv[5]), *argv[6:]))
        elif cmd == "owners-ok" and len(argv) == 2:
            import os
            with open("/proc/self/mountinfo") as f:
                return 0 if owners_supported(os.path.realpath(argv[1]), f.read()) else 1
        elif cmd == "usable" and len(argv) == 2:
            return 0 if usable(argv[1]) else 1
        elif cmd == "safe-to-erase" and len(argv) == 2:
            return 0 if is_candidate(lsblk(), argv[1]) else 1
        elif cmd == "set-config" and len(argv) == 4:
            value = sys.stdin.readline().strip() if argv[3] == "-" else argv[3]
            with open(argv[1]) as f:
                text = f.read()
            new = set_config(text, argv[2], value)   # fails here, before the file is touched
            with open(argv[1], "w") as f:
                f.write(new)
        else:
            print(__doc__)
            return 2
    except (ValueError, OSError, subprocess.CalledProcessError) as e:
        print(f"Error: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
