#!/usr/bin/env bash
# homemedia installer for Ubuntu / Debian.
#
#   sudo ./install.sh            install or update
#   sudo ./install.sh --drive    also (re)ask about using an external USB drive
#
# Safe to run again: re-running updates the code and restarts the server,
# keeping your settings and library.
set -euo pipefail

ASK_DRIVE=0
for arg in "$@"; do
  case "$arg" in
    --drive) ASK_DRIVE=1 ;;
    *) echo "Unknown option: $arg"; exit 1 ;;
  esac
done

APP_DIR=/opt/homemedia
DATA_DIR=/var/lib/homemedia
CONF_DIR=/etc/homemedia
CONF=$CONF_DIR/config.toml
MEDIA_DIR=/srv/media
PORT=4533
# The external drive (if used) is mounted here, and its "videos" folder appears
# as $MEDIA_DIR/videos, so the server and the shared folder never need to change.
DRIVE_MOUNT=/mnt/homemedia-drive
DRIVE_BACKUPS=$DRIVE_MOUNT/homemedia-backups
# Devices allowed to use the shared folder: this machine, the home network, Tailscale.
SMB_HOSTS="127.0.0.1 10. 172.16.0.0/12 192.168. 100.64.0.0/10 fe80::/10 fc00::/7"
SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

say()  { printf '\n\033[1;34m==>\033[0m \033[1m%s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }

if [[ $EUID -ne 0 ]]; then
  echo "Please run with sudo:  sudo ./install.sh"
  exit 1
fi

LOGIN_USER="${SUDO_USER:-}"
if [[ -z "$LOGIN_USER" || "$LOGIN_USER" == "root" ]]; then
  LOGIN_USER="$(logname 2>/dev/null || true)"
fi

FIRST_INSTALL=0
[[ -f "$CONF" ]] || FIRST_INSTALL=1

# ---------------------------------------------------------------- questions
if [[ $FIRST_INSTALL -eq 1 ]]; then
  say "Welcome! A few quick questions."
  read -rp "Pick a username for the music app [me]: " HM_USER </dev/tty
  HM_USER="${HM_USER:-me}"
  while true; do
    read -rsp "Pick a password: " HM_PASS </dev/tty; echo
    read -rsp "Type it again: " HM_PASS2 </dev/tty; echo
    [[ -n "$HM_PASS" && "$HM_PASS" == "$HM_PASS2" ]] && break
    warn "Passwords were empty or didn't match. Try again."
  done
  SETUP_SHARE=n
  if [[ -n "$LOGIN_USER" ]]; then
    read -rp "Set up a shared folder so you can drag music in from your Mac? [Y/n]: " SETUP_SHARE </dev/tty
    SETUP_SHARE="${SETUP_SHARE:-y}"
  fi
fi

# ---------------------------------------------------------------- packages
say "Installing system packages (this can take a few minutes)…"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
PKGS=(python3 python3-venv python3-pip ffmpeg avahi-daemon git ufw unattended-upgrades exfatprogs rsync)
[[ "${SETUP_SHARE:-n}" =~ ^[Yy] ]] && PKGS+=(samba)
apt-get install -y -qq "${PKGS[@]}" >/dev/null

# ---------------------------------------------------------------- user + folders
say "Creating folders…"
id homemedia &>/dev/null || useradd --system --home "$DATA_DIR" --shell /usr/sbin/nologin homemedia
# One shared "media" group for everything that works on the media files: the
# server, you, and (with the add-on) Radarr and Sonarr.
getent group media >/dev/null || groupadd --system media
usermod -aG media homemedia
[[ -n "$LOGIN_USER" ]] && usermod -aG media "$LOGIN_USER"
mkdir -p "$DATA_DIR" "$CONF_DIR"
chown -R homemedia:homemedia "$DATA_DIR"
chmod 750 "$DATA_DIR"
# Media folders: set the owner and permissions only when creating them. On a
# re-run, existing folders are left alone, so settings made since (such as the
# shared "media" group from install-arr.sh) are kept.
make_media_dir() {
  [[ -d "$1" ]] && return 0
  mkdir -p "$1"
  [[ -n "$LOGIN_USER" ]] && chown "$LOGIN_USER":"$LOGIN_USER" "$1"
  chmod 755 "$1"
}
make_media_dir "$MEDIA_DIR"
make_media_dir "$MEDIA_DIR/music"
make_media_dir "$MEDIA_DIR/videos"

# ---------------------------------------------------------------- code
say "Installing homemedia…"
mkdir -p "$APP_DIR"
rm -rf "$APP_DIR/homemedia"
cp -r "$SRC_DIR/homemedia" "$SRC_DIR/requirements.txt" "$APP_DIR/"
[[ -d "$APP_DIR/venv" ]] || python3 -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --upgrade pip
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

# ---------------------------------------------------------------- config
if [[ $FIRST_INSTALL -eq 1 ]]; then
  say "Saving settings…"
  q() { python3 -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$1"; }
  cat > "$CONF" <<EOF
# homemedia settings. After editing, run:  sudo systemctl restart homemedia
music_dir = "$MEDIA_DIR/music"
videos_dir = "$MEDIA_DIR/videos"
data_dir = "$DATA_DIR"
username = $(q "$HM_USER")
password = $(q "$HM_PASS")
port = $PORT
# How often to look for new music, in minutes (0 = only at startup / on demand)
scan_interval_minutes = 15
server_name = "homemedia"
EOF
fi
chown root:homemedia "$CONF"
chmod 640 "$CONF"

# ---------------------------------------------------------------- TMDB key (posters and details)
# Asked once. The key is only stored in the settings file, which only the
# server and administrators can read.
if ! grep -qE '^#? *tmdb_api_key' "$CONF"; then
  say "Movie posters and details (optional)"
  echo "homemedia gets posters, descriptions and cast from TMDB (free)."
  echo "Get a key at themoviedb.org → Settings → API, then paste it here."
  read -rsp "TMDB API key (press Enter to skip, add it later): " TMDB_KEY </dev/tty; echo
  if [[ -n "$TMDB_KEY" ]]; then
    printf '%s\n' "$TMDB_KEY" | PYTHONPATH="$SRC_DIR" python3 -m homemedia.drive set-config "$CONF" tmdb_api_key -
    echo "Saved."
  else
    printf '%s\n' '# tmdb_api_key = ""   # paste your TMDB key between the quotes, remove the #, then restart' >> "$CONF"
  fi
  unset TMDB_KEY
fi

# ---------------------------------------------------------------- external drive
# Mount a USB drive at the same place on every boot and use it for the videos,
# so a reboot never leaves the server looking at an empty folder.
drive_configured() { grep -q '# homemedia-drive' /etc/fstab; }
setting() { HOMEMEDIA_CONFIG="$CONF" PYTHONPATH="$APP_DIR" "$APP_DIR/venv/bin/python" -m homemedia.config "$1"; }
has_files() { [[ -n "$(find "$1" -mindepth 1 ! -type d -print -quit 2>/dev/null)" ]]; }
is_empty() { [[ -z "$(find "$1" -mindepth 1 -print -quit 2>/dev/null)" ]]; }
move_to_drive() {  # from to: each file is deleted only after it has been copied
  [[ -d "$1" ]] || return 0
  # exFAT/NTFS drives can't store owners or permissions: copy files and dates only.
  local flags=(-a)
  [[ "${NATIVE:-1}" -eq 1 ]] || flags=(-rt --no-perms --no-owner --no-group)
  rsync "${flags[@]}" --remove-source-files "$1/" "$2/" || return 1
  find "$1" -mindepth 1 -depth -type d -empty -delete
  is_empty "$1"
}
if ! drive_configured && { [[ $ASK_DRIVE -eq 1 ]] || [[ ! -f $CONF_DIR/no-drive ]]; }; then
  mapfile -t DRIVES < <(PYTHONPATH="$SRC_DIR" python3 -m homemedia.drive list || true)
  if [[ ${#DRIVES[@]} -eq 0 ]]; then
    [[ $ASK_DRIVE -eq 1 ]] && warn "No USB drive found. Plug it in and run  sudo ./install.sh --drive  again."
  else
    say "External drive"
    echo "Found these USB drives:"
    for i in "${!DRIVES[@]}"; do
      IFS='|' read -r d_path d_size d_fs d_label d_uuid d_model _ <<<"${DRIVES[$i]}"
      echo "  $((i + 1))) $d_model  $d_size  ${d_label:-no name}  (${d_fs:-not formatted})  $d_path"
    done
    read -rp "Use one for your videos? Type its number, or press Enter to skip: " PICK </dev/tty
    if [[ "$PICK" =~ ^[0-9]+$ ]] && (( PICK >= 1 && PICK <= ${#DRIVES[@]} )); then
      IFS='|' read -r d_path d_size d_fs d_label d_uuid d_model _ <<<"${DRIVES[$((PICK - 1))]}"
      if ! PYTHONPATH="$SRC_DIR" python3 -m homemedia.drive usable "$d_fs"; then
        warn "This drive is ${d_fs:-not formatted} which Linux can't use for this."
        warn "It can be erased and formatted for Linux. EVERYTHING ON IT WILL BE DELETED."
        read -rp "Type ERASE to erase and format it, or press Enter to skip: " CONFIRM </dev/tty
        if [[ "$CONFIRM" == "ERASE" ]] && ! PYTHONPATH="$SRC_DIR" python3 -m homemedia.drive safe-to-erase "$d_path"; then
          # Checked again right before erasing: it must still be a USB drive that
          # doesn't hold the running system (at any depth).
          warn "That drive can't be erased safely. Nothing was changed."
          d_fs=""
        elif [[ "$CONFIRM" == "ERASE" ]]; then
          umount "$d_path" 2>/dev/null || true
          mkfs.ext4 -F -q -L homemedia "$d_path"
          d_fs=ext4
          d_uuid="$(blkid -s UUID -o value "$d_path")"
        else
          d_fs=""
        fi
      fi
      if [[ -n "$d_fs" ]]; then
        # Desktop Ubuntu may have opened it somewhere else already.
        umount "$d_path" 2>/dev/null || true
        mkdir -p "$DRIVE_MOUNT"
        # Windows/Mac-formatted drives have no owners; files get the shared media group.
        DRIVE_GID="$(getent group media | cut -d: -f3)"
        DRIVE_UID="$(id -u "${LOGIN_USER:-root}")"
        if LINE="$(PYTHONPATH="$SRC_DIR" python3 -m homemedia.drive fstab "$d_uuid" "$d_fs" "$DRIVE_MOUNT" "$DRIVE_UID" "$DRIVE_GID")"; then
          cp /etc/fstab /etc/fstab.before-homemedia
          echo "$LINE" >> /etc/fstab
          systemctl daemon-reload
          if ! mount "$DRIVE_MOUNT"; then
            DRIVE_OK=0
          elif [[ -L "$DRIVE_MOUNT/videos" || -L "$DRIVE_MOUNT/inbox" || -L "$DRIVE_BACKUPS" ]]; then
            # A shortcut (symlink) where a folder should be could point anywhere,
            # e.g. at /etc; changing owners on it would change the system instead.
            warn "This drive has a shortcut where its videos, inbox or backup folder should be."
            warn "For safety it won't be used. Remove the shortcut on another computer and try again."
            umount "$DRIVE_MOUNT" 2>/dev/null || true
            DRIVE_OK=0
          else
            DRIVE_OK=1
            NEW_VIDEOS=0 NEW_BACKUPS=0
            [[ -d "$DRIVE_MOUNT/videos" ]] || NEW_VIDEOS=1
            [[ -d "$DRIVE_BACKUPS" ]] || NEW_BACKUPS=1
            mkdir -p "$DRIVE_MOUNT/videos" "$DRIVE_MOUNT/inbox"
            NATIVE=0
            [[ "$d_fs" != exfat && "$d_fs" != vfat && "$d_fs" != ntfs ]] && NATIVE=1
            # Permissions only for folders made just now (a reused drive keeps its own).
            if [[ $NATIVE -eq 1 ]]; then
              if [[ $NEW_VIDEOS -eq 1 ]]; then
                [[ -n "$LOGIN_USER" ]] && chown "$LOGIN_USER":"$LOGIN_USER" "$DRIVE_MOUNT/videos" "$DRIVE_MOUNT/inbox"
                chmod 755 "$DRIVE_MOUNT" "$DRIVE_MOUNT/videos" "$DRIVE_MOUNT/inbox"
              fi
              mkdir -p "$DRIVE_BACKUPS"
              if [[ $NEW_BACKUPS -eq 1 ]]; then
                chown homemedia:homemedia "$DRIVE_BACKUPS"
                chmod 700 "$DRIVE_BACKUPS"
              fi
            fi

            # The folders the server really uses (they can be changed in the settings).
            VIDEOS_DIR="$(setting videos_dir)"
            INBOX_DIR="$(setting inbox_dir)"
            make_media_dir "$VIDEOS_DIR"
            make_media_dir "$INBOX_DIR"

            # Anything already in them moves onto the drive first; otherwise it
            # would be hidden behind the drive.
            if has_files "$VIDEOS_DIR" || has_files "$INBOX_DIR"; then
              read -rp "Move the videos (and inbox rips) already on the laptop onto the drive? [Y/n]: " MOVE </dev/tty
            else
              MOVE=y   # only empty folders: nothing to lose, move them quietly
            fi
            if [[ "${MOVE:-y}" =~ ^[Yy] ]]; then
              # Pause the Finder shared folder so nothing new lands mid-move.
              SMB_WAS_ON=0
              if systemctl is-active --quiet smbd 2>/dev/null; then systemctl stop smbd; SMB_WAS_ON=1; fi
              has_files "$VIDEOS_DIR" && echo "Moving videos (this can take a while for big libraries)…"
              move_to_drive "$VIDEOS_DIR" "$DRIVE_MOUNT/videos" || true
              move_to_drive "$INBOX_DIR" "$DRIVE_MOUNT/inbox" || true
              [[ $SMB_WAS_ON -eq 1 ]] && systemctl start smbd
            fi

            # Link each folder to the drive, but only if it's now empty, so
            # nothing on the laptop is ever hidden.
            VIDEOS_LINKED=0 INBOX_LINKED=0
            if is_empty "$VIDEOS_DIR"; then
              echo "$DRIVE_MOUNT/videos $VIDEOS_DIR none bind,nofail,x-systemd.requires-mounts-for=$DRIVE_MOUNT 0 0  # homemedia-drive videos" >> /etc/fstab
              VIDEOS_LINKED=1
            fi
            if is_empty "$INBOX_DIR"; then
              echo "$DRIVE_MOUNT/inbox $INBOX_DIR none bind,nofail,x-systemd.requires-mounts-for=$DRIVE_MOUNT 0 0  # homemedia-drive inbox" >> /etc/fstab
              INBOX_LINKED=1
            fi
            systemctl daemon-reload
            [[ $VIDEOS_LINKED -eq 1 ]] && { mount "$VIDEOS_DIR" || warn "Couldn't link the videos folder yet; it will be linked on the next restart."; }
            [[ $INBOX_LINKED -eq 1 ]] && { mount "$INBOX_DIR" || true; }
            # A plain copy of the nightly backups, only where the drive can keep it
            # private (Linux format). For exFAT/NTFS drives, use setup-usb-backup.sh.
            if [[ $NATIVE -eq 1 ]]; then
              PYTHONPATH="$SRC_DIR" python3 -m homemedia.drive set-config "$CONF" backup_copy_dir "$DRIVE_BACKUPS"
            else
              echo "Tip: for an encrypted copy of your backups on this drive, run  sudo ./setup-usb-backup.sh"
            fi
            rm -f "$CONF_DIR/no-drive"
            if [[ $VIDEOS_LINKED -eq 1 ]]; then
              echo "Done: the drive opens at $DRIVE_MOUNT on every start, and $VIDEOS_DIR is on it."
            else
              warn "The drive is set up, but $VIDEOS_DIR still has files in it, so it stays on the laptop for now."
              warn "Move what's left in it to $DRIVE_MOUNT/videos, then run  sudo ./install.sh --drive  again."
            fi
            [[ $INBOX_LINKED -eq 1 ]] || warn "The inbox ($INBOX_DIR) still has files in it, so it stays on the laptop for now."
          fi
          if [[ $DRIVE_OK -eq 0 ]]; then
            warn "Couldn't use the drive. Putting things back as they were."
            cp /etc/fstab.before-homemedia /etc/fstab
            systemctl daemon-reload
          fi
        else
          warn "Couldn't set up this drive."
        fi
      fi
    else
      touch "$CONF_DIR/no-drive"
      echo "Skipped. To set up a drive later:  sudo ./install.sh --drive"
    fi
  fi
fi
# Drives set up by an earlier version gave files to the homemedia group only, so
# Radarr/Sonarr couldn't use them. Switch them to the shared media group.
OLD_GID="$(getent group homemedia | cut -d: -f3)"
NEW_GID="$(getent group media | cut -d: -f3)"
if drive_configured && grep -E "# homemedia-drive$" /etc/fstab | grep -q "gid=$OLD_GID,"; then
  sed -i -E "/# homemedia-drive$/ s/gid=$OLD_GID,/gid=$NEW_GID,/" /etc/fstab
  systemctl daemon-reload
  warn "Updated the external drive's settings. Restart the laptop (sudo reboot) to apply them."
fi
if drive_configured; then
  mount -a 2>/dev/null || warn "The external drive isn't connected right now."
fi

# ---------------------------------------------------------------- service
say "Setting it to start automatically…"
# Restrictions on what homemedia may do. If a bug (or a malicious media file
# exploiting ffmpeg) ever took over the process, it could only write to its own
# data folder and couldn't gain extra rights. Media folders stay readable.
HARDEN="NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=strict
ProtectHome=read-only
ReadWritePaths=$DATA_DIR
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
CapabilityBoundingSet=
AmbientCapabilities=
RestrictAddressFamilies=AF_INET AF_INET6 AF_UNIX
UMask=0027"
# Wait for the external drive's videos folder (if there is one) before starting.
DRIVE_UNIT=""
VIDEOS_BIND="$(awk '/# homemedia-drive videos$/ {print $2; exit}' /etc/fstab 2>/dev/null || true)"
if [[ -n "$VIDEOS_BIND" ]]; then
  DRIVE_UNIT="$(systemd-escape --path --suffix=mount "$VIDEOS_BIND")"
fi
cat > /etc/systemd/system/homemedia.service <<EOF
[Unit]
Description=homemedia music server
After=network-online.target $DRIVE_UNIT
Wants=network-online.target $DRIVE_UNIT

[Service]
User=homemedia
Group=homemedia
Environment=HOMEMEDIA_CONFIG=$CONF
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/python -m homemedia
Restart=on-failure
RestartSec=5
$HARDEN

[Install]
WantedBy=multi-user.target
EOF

# Nightly backup of homemedia's data (playlists, favourites, profiles), last 14 kept.
cat > /etc/systemd/system/homemedia-backup.service <<EOF
[Unit]
Description=Back up homemedia's data

[Service]
Type=oneshot
User=homemedia
Group=homemedia
Environment=HOMEMEDIA_CONFIG=$CONF
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/python -m homemedia.backup
$HARDEN
# Backups are also copied to the external drive, if there is one ("-": fine if not).
ReadWritePaths=-$DRIVE_BACKUPS
EOF
cat > /etc/systemd/system/homemedia-backup.timer <<EOF
[Unit]
Description=Back up homemedia's data every night

[Timer]
OnCalendar=*-*-* 03:30:00
RandomizedDelaySec=15min
Persistent=true

[Install]
WantedBy=timers.target
EOF

systemctl daemon-reload
systemctl enable homemedia >/dev/null 2>&1
systemctl restart homemedia
systemctl enable --now homemedia-backup.timer >/dev/null 2>&1 || true

# ---------------------------------------------------------------- app admin profile
# The homemedia app has its own logins (profiles). The admin password is
# separate from the music app password and is stored only as a secure hash.
hm_profiles() {
  sudo -u homemedia env HOMEMEDIA_CONFIG="$CONF" "$APP_DIR/venv/bin/python" -m homemedia.profiles "$@"
}
if ! hm_profiles has-admin; then
  say "Your login for the homemedia app"
  read -rp "Your name, as shown on the \"Who's watching?\" screen [You]: " ADMIN_NAME </dev/tty
  ADMIN_NAME="${ADMIN_NAME:-You}"
  while true; do
    read -rsp "Pick a password for the app (at least 8 characters): " ADMIN_PASS </dev/tty; echo
    read -rsp "Type it again: " ADMIN_PASS2 </dev/tty; echo
    if [[ ${#ADMIN_PASS} -ge 8 && "$ADMIN_PASS" == "$ADMIN_PASS2" ]]; then break; fi
    warn "Passwords were too short or didn't match. Try again."
  done
  printf '%s\n' "$ADMIN_PASS" | hm_profiles create-admin "$ADMIN_NAME"
  unset ADMIN_PASS ADMIN_PASS2
  echo "Kids profiles can only be left with a household PIN."
  while true; do
    read -rsp "Pick a household PIN (4-8 digits, Enter to skip): " HPIN </dev/tty; echo
    [[ -z "$HPIN" ]] && break
    if [[ "$HPIN" =~ ^[0-9]{4,8}$ ]]; then printf '%s\n' "$HPIN" | hm_profiles set-household-pin; break; fi
    warn "A PIN is 4 to 8 digits."
  done
  unset HPIN
fi

# ---------------------------------------------------------------- automatic security updates
say "Turning on automatic security updates…"
cat > /etc/apt/apt.conf.d/20auto-upgrades <<EOF
APT::Periodic::Update-Package-Lists "1";
APT::Periodic::Unattended-Upgrade "1";
EOF
cat > /etc/apt/apt.conf.d/52homemedia-unattended <<EOF
// Some security fixes need a restart. Do it at 4:30 am, when nobody's watching.
Unattended-Upgrade::Automatic-Reboot "true";
Unattended-Upgrade::Automatic-Reboot-Time "04:30";
EOF

# ---------------------------------------------------------------- homemedia.local on IPv4 only
# Starlink gives devices IPv6 addresses too. If homemedia.local also pointed
# at the laptop's IPv6 address, Macs and iPhones would often try that first,
# get blocked by the firewall (which only trusts the home network's IPv4
# addresses) and hang before falling back. Advertising IPv4 only avoids that.
if [[ -f /etc/avahi/avahi-daemon.conf ]]; then
  sed -i -E 's/^#?use-ipv6=.*/use-ipv6=no/; s/^#?publish-aaaa-on-ipv4=.*/publish-aaaa-on-ipv4=no/' /etc/avahi/avahi-daemon.conf
  systemctl restart avahi-daemon 2>/dev/null || true
fi

# ---------------------------------------------------------------- laptop: ignore lid
mkdir -p /etc/systemd/logind.conf.d
cat > /etc/systemd/logind.conf.d/homemedia-lid.conf <<EOF
# Keep the laptop running with the lid closed (it's a server now).
[Login]
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
EOF

# ---------------------------------------------------------------- shared folder
if [[ "${SETUP_SHARE:-n}" =~ ^[Yy] ]]; then
  say "Setting up the shared folder…"
  if ! grep -q '^\[media\]' /etc/samba/smb.conf; then
    cat >> /etc/samba/smb.conf <<EOF

[media]
   comment = homemedia music and videos
   path = $MEDIA_DIR
   valid users = $LOGIN_USER
   hosts allow = $SMB_HOSTS
   read only = no
   create mask = 0644
   directory mask = 0755
   fruit:metadata = stream
   vfs objects = catia fruit streams_xattr
EOF
  fi
  printf '%s\n%s\n' "$HM_PASS" "$HM_PASS" | smbpasswd -s -a "$LOGIN_USER" >/dev/null
  systemctl restart smbd
fi

# Shared folders set up by older versions: only answer home-network and Tailscale devices.
if [[ -f /etc/samba/smb.conf ]] && grep -q '^\[media\]' /etc/samba/smb.conf && \
   ! sed -n '/^\[media\]/,/^\[/p' /etc/samba/smb.conf | grep -q "hosts allow"; then
  sed -i "/^\[media\]/a\   hosts allow = $SMB_HOSTS" /etc/samba/smb.conf
  systemctl restart smbd 2>/dev/null || true
fi

# ---------------------------------------------------------------- firewall
# Only devices on the home network or on Tailscale can reach the server.
# Everything else coming in is blocked. Outgoing traffic is unaffected.
say "Turning on the firewall…"
LAN_RANGES=(10.0.0.0/8 172.16.0.0/12 192.168.0.0/16)
# IPv6 home-network ranges, only if the firewall has IPv6 turned on.
if grep -qi '^IPV6=yes' /etc/default/ufw 2>/dev/null; then
  LAN_RANGES+=(fe80::/10 fc00::/7)
fi
FW_OK=1
# IPv4 and Tailscale rules must all succeed; IPv6 rules are a bonus (some
# systems can't do IPv6 firewalling), so their failure doesn't count.
fw() {
  local a
  if ufw "$@" >/dev/null 2>&1; then return 0; fi
  for a in "$@"; do [[ "$a" == *:* && "$a" == */* ]] && return 0; done
  FW_OK=0
}
allow_port() {  # port protocol label
  local src
  for src in "${LAN_RANGES[@]}"; do
    fw allow from "$src" to any port "$1" proto "$2" comment "homemedia: $3"
  done
  fw allow in on tailscale0 to any port "$1" proto "$2" comment "homemedia: $3 (Tailscale)"
}
fw default deny incoming
fw default allow outgoing
allow_port 22 tcp "remote login (SSH)"
allow_port "$PORT" tcp "music, videos and status page"
# HTTPS through `tailscale serve` (see docs/SECURITY.md) arrives on Tailscale only.
fw allow in on tailscale0 to any port 443 proto tcp comment "homemedia: HTTPS (Tailscale)"
# Lets Tailscale connect devices directly instead of through its slower relays.
fw allow 41641/udp comment "Tailscale direct connections"
for src in "${LAN_RANGES[@]}"; do
  fw allow from "$src" to any port 5353 proto udp comment "homemedia: homemedia.local names"
done
if [[ -f /etc/samba/smb.conf ]] && grep -q '^\[media\]' /etc/samba/smb.conf; then
  allow_port 445 tcp "shared folder"
  allow_port 139 tcp "shared folder"
  allow_port 137 udp "shared folder"
  allow_port 138 udp "shared folder"
fi
# Only switch the firewall on if every rule went in, so SSH can't get locked out.
if [[ $FW_OK -eq 1 ]] && ufw --force enable >/dev/null 2>&1; then
  :
else
  warn "Couldn't set up the firewall completely, so it was left off. Everything else is set up."
  warn "See which rules were added with:  sudo ufw show added"
fi

# ---------------------------------------------------------------- done
sleep 2
HOST="$(hostname).local"
IP="$(hostname -I | awk '{print $1}')"
if systemctl is-active --quiet homemedia; then
  say "All done! homemedia is running."
else
  warn "homemedia didn't start. See what went wrong with:  sudo journalctl -u homemedia -n 50"
  exit 1
fi
cat <<EOF

  homemedia app (open on your phone):        http://$HOST:$PORT
  Status page:                               http://$HOST:$PORT/status
                                     or:     http://$IP:$PORT/status

  In Amperfy on your iPhone:
     Server URL:  http://$HOST:$PORT
     Username / password:  the ones you just picked
EOF
if [[ "${SETUP_SHARE:-n}" =~ ^[Yy] ]]; then
cat <<EOF

  Add music from your Mac:  Finder → Go → Connect to Server →  smb://$HOST/media
     Log in as "$LOGIN_USER" with the password you just picked,
     then drop albums into the "music" folder.
EOF
fi
if [[ $FIRST_INSTALL -eq 1 ]]; then
cat <<EOF

  Reboot once (sudo reboot) so the "keep running with the lid closed" setting kicks in.
EOF
fi
echo
