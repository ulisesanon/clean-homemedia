#!/usr/bin/env bash
# Optional: keep a second copy of homemedia's backups on a USB drive or stick.
#
#   sudo ./setup-usb-backup.sh
#
# Every night, after homemedia's own backup, restic copies these onto the USB
# drive, encrypted:
#   - homemedia's nightly backups (profiles, playlists, watch progress, settings)
#   - the settings folder /etc/homemedia (not the backup password itself)
#   - Radarr's and Sonarr's own backups, if they're installed
# Your media files are not included (too big; you have the discs).
#
# Everything stays on this machine. Nothing is sent to the internet or any cloud.
# Safe to run again.
set -euo pipefail

CONF_DIR=/etc/homemedia
ENV_FILE=$CONF_DIR/restic.env
MOUNT=/mnt/homemedia-backup
VIDEO_DRIVE_MOUNT=/mnt/homemedia-drive
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

say()  { printf '\n\033[1;34m==>\033[0m \033[1m%s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m%s\033[0m\n' "$*"; exit 1; }
drive() { PYTHONPATH="$SRC_DIR" python3 -m homemedia.drive "$@"; }
REUSED=0

[[ $EUID -eq 0 ]] || die "Please run with sudo:  sudo ./setup-usb-backup.sh"
[[ -f $CONF_DIR/config.toml ]] || die "Install homemedia first:  sudo ./install.sh"

say "Installing restic (the backup tool)…"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq restic >/dev/null

# ---------------------------------------------------------------- choose the drive (first time only)
if [[ -f $ENV_FILE ]]; then
  say "Already set up; updating the nightly schedule."
  # shellcheck source=/dev/null
  REPO="$(. "$ENV_FILE"; echo "$RESTIC_REPOSITORY")"
else
  mapfile -t DRIVES < <(drive list || true)
  if [[ ${#DRIVES[@]} -eq 0 ]]; then
    cat <<EOF

No USB drive or stick is plugged in.

A backup is only useful if it's on a different drive from the one it protects.
homemedia's own nightly backups are already on the laptop's disk, so if that
disk fails, they're gone with it. A small USB stick (16 GB or more is plenty)
left plugged into the laptop fixes that.

Plug one in, then run this again:  sudo ./setup-usb-backup.sh
EOF
    exit 0
  fi

  say "Where should the backups go?"
  for i in "${!DRIVES[@]}"; do
    IFS='|' read -r d_path d_size d_fs d_label _ d_model d_mount <<<"${DRIVES[$i]}"
    note=""
    [[ "$d_mount" == "$VIDEO_DRIVE_MOUNT" ]] && note="  ← your videos drive"
    echo "  $((i + 1))) $d_model  $d_size  ${d_label:-no name}  (${d_fs:-not formatted})  $d_path$note"
  done
  read -rp "Type its number, or press Enter to cancel: " PICK </dev/tty
  if ! [[ "$PICK" =~ ^[0-9]+$ ]] || (( PICK < 1 || PICK > ${#DRIVES[@]} )); then
    echo "Cancelled."; exit 0
  fi
  IFS='|' read -r d_path d_size d_fs d_label d_uuid d_model d_mount <<<"${DRIVES[$((PICK - 1))]}"

  if [[ "$d_mount" == "$VIDEO_DRIVE_MOUNT" ]]; then
    # Already mounted at boot by install.sh. It's still a different drive from
    # the laptop's own disk, where the data lives.
    TARGET=$VIDEO_DRIVE_MOUNT
    echo "Using your videos drive. That protects you if the laptop's disk fails;"
    echo "a separate USB stick would also protect you if this drive fails."
  else
    if ! drive usable "$d_fs"; then
      warn "This drive is ${d_fs:-not formatted}, which Linux can't use for this."
      warn "It can be erased and formatted. EVERYTHING ON IT WILL BE DELETED."
      read -rp "Type ERASE to erase and format it, or press Enter to cancel: " CONFIRM </dev/tty
      [[ "$CONFIRM" == "ERASE" ]] || { echo "Cancelled. Nothing was changed."; exit 0; }
      # Check again, right before erasing, that it's still a USB drive that
      # doesn't hold the running system (at any depth).
      drive safe-to-erase "$d_path" || die "That drive can't be erased safely. Nothing was changed."
      umount "$d_path" 2>/dev/null || true
      mkfs.ext4 -F -q -L hm-backup "$d_path"
      d_fs=ext4
      d_uuid="$(blkid -s UUID -o value "$d_path")"
    fi
    # Mount it at the same place on every boot (nofail: start normally without it).
    umount "$d_path" 2>/dev/null || true
    mkdir -p "$MOUNT"
    LINE="$(drive fstab "$d_uuid" "$d_fs" "$MOUNT" 0 0 homemedia-backup)" || die "Couldn't set up this drive."
    OLD_LINE="$(grep '# homemedia-backup$' /etc/fstab || true)"
    if [[ "$OLD_LINE" != "$LINE" ]]; then
      if [[ -n "$OLD_LINE" ]]; then
        # Left over from an earlier, unfinished setup with a different drive.
        warn "A different backup drive was set up before:"
        warn "  $OLD_LINE"
        read -rp "Replace it with this drive? [y/N]: " REPLACE </dev/tty
        [[ "$REPLACE" =~ ^[Yy] ]] || { echo "Cancelled. Nothing was changed."; exit 0; }
        umount "$MOUNT" 2>/dev/null || true
      fi
      cp /etc/fstab /etc/fstab.before-homemedia-backup
      sed -i '/# homemedia-backup$/d' /etc/fstab
      echo "$LINE" >> /etc/fstab
      systemctl daemon-reload
    fi
    mount "$MOUNT" || die "Couldn't open the drive."
    TARGET=$MOUNT
  fi

  REPO="$TARGET/homemedia-restic"
  mkdir -p "$REPO"
  chmod 700 "$REPO" 2>/dev/null || true

  NEW_PASSWORD=1
  if [[ -f "$REPO/config" ]]; then
    # This drive already holds a homemedia backup (e.g. after reinstalling the laptop).
    echo "This drive already has a homemedia backup on it."
    read -rsp "Paste its backup password (from your password manager): " PASSWORD </dev/tty; echo
    RESTIC_REPOSITORY="$REPO" RESTIC_PASSWORD="$PASSWORD" restic cat config >/dev/null 2>&1 \
      || die "That password doesn't open it. Nothing was changed."
    NEW_PASSWORD=0
    REUSED=1
  else
    # A long random password. restic encrypts the backup with it; without it the
    # backup can't be opened, by anyone, including you.
    PASSWORD="$(head -c 32 /dev/urandom | base64 | tr -d '\n')"
    RESTIC_REPOSITORY="$REPO" RESTIC_PASSWORD="$PASSWORD" restic init >/dev/null
  fi
  ( umask 077
    printf 'RESTIC_REPOSITORY=%q\nRESTIC_PASSWORD=%q\n' "$REPO" "$PASSWORD" > "$ENV_FILE" )
  chown root:root "$ENV_FILE"
  chmod 600 "$ENV_FILE"
  if [[ $NEW_PASSWORD -eq 1 ]]; then
  cat <<EOF

  ┌──────────────────────────────────────────────────────────────────────┐
    Your backup password (shown only this once):

        $PASSWORD

    Save it now in your password manager, as "homemedia USB backup".
    Without it, the backup can't be restored, not even by you.
    (A copy is kept on this laptop, readable only by administrators.)
  └──────────────────────────────────────────────────────────────────────┘

EOF
  read -rp "Press Enter once you've saved it… " _ </dev/tty
  fi
  unset PASSWORD
fi

# ---------------------------------------------------------------- nightly and weekly jobs
say "Setting up the nightly backup…"
install -m 755 "$SRC_DIR/tools/homemedia-restic" /usr/local/sbin/homemedia-restic
# Restricted: can read what it backs up, can only write inside its own backup
# folder on the USB drive, and has no network access at all. CAP_DAC_OVERRIDE
# lets it write there even when the drive's format (exFAT/NTFS, e.g. the videos
# drive) gives files to another owner; everywhere else is read-only to it.
HARDEN="NoNewPrivileges=yes
PrivateTmp=yes
PrivateNetwork=yes
RestrictAddressFamilies=AF_UNIX
ProtectSystem=strict
ProtectHome=yes
ReadWritePaths=$REPO
CacheDirectory=homemedia-restic
CapabilityBoundingSet=CAP_DAC_READ_SEARCH CAP_DAC_OVERRIDE
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectKernelLogs=yes
ProtectControlGroups=yes
ProtectClock=yes
ProtectHostname=yes
RestrictSUIDSGID=yes
RestrictRealtime=yes
RestrictNamespaces=yes
LockPersonality=yes
SystemCallArchitectures=native
UMask=0077
Nice=10
IOSchedulingClass=idle"

cat > /etc/systemd/system/homemedia-restic.service <<EOF
[Unit]
Description=Copy homemedia's backups to the USB drive
After=homemedia-backup.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/homemedia-restic backup
$HARDEN
EOF
cat > /etc/systemd/system/homemedia-restic.timer <<EOF
[Unit]
Description=Copy homemedia's backups to the USB drive every night

[Timer]
# homemedia's own backup runs at 03:30 (up to 15 minutes later).
OnCalendar=*-*-* 04:05:00
Persistent=true

[Install]
WantedBy=timers.target
EOF
cat > /etc/systemd/system/homemedia-restic-check.service <<EOF
[Unit]
Description=Check the USB backup isn't damaged
After=homemedia-restic.service

[Service]
Type=oneshot
ExecStart=/usr/local/sbin/homemedia-restic check
$HARDEN
EOF
cat > /etc/systemd/system/homemedia-restic-check.timer <<EOF
[Unit]
Description=Check the USB backup every week

[Timer]
OnCalendar=Sun *-*-* 05:15:00
Persistent=true

[Install]
WantedBy=timers.target
EOF
systemctl daemon-reload
systemctl enable --now homemedia-restic.timer homemedia-restic-check.timer >/dev/null 2>&1

if [[ $REUSED -eq 1 ]]; then
  # Reconnected an existing backup (e.g. after reinstalling the laptop). Don't
  # back up the fresh install now: the old backup should stay the newest one
  # until it has been restored.
  say "Connected to the backup already on this drive."
  echo "  Nothing was backed up yet, so your older backups stay first in line."
  echo "  To bring them back, follow 'Restore from the USB backup' in docs/SECURITY.md"
  echo "  now. Nightly backups start tonight."
  echo
  exit 0
fi

say "Making the first backup now…"
systemctl start homemedia-backup.service 2>/dev/null || true
if systemctl start homemedia-restic.service; then
  say "All done. A copy goes to the USB drive every night."
  echo "  See the saved backups:  sudo homemedia-restic snapshots"
  echo "  How to restore:         'Restore from the USB backup' in docs/SECURITY.md"
else
  warn "The first backup didn't work. See why with:  sudo journalctl -u homemedia-restic -n 30"
  exit 1
fi
echo "  Leave the drive plugged in. If it's unplugged, backups pause and catch up when it's back."
echo
