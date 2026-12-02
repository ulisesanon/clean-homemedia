#!/usr/bin/env bash
# homemedia installer for Ubuntu / Debian.
#
#   sudo ./install.sh
#
# Safe to run again: re-running updates the code and restarts the server,
# keeping your settings and library.
set -euo pipefail

APP_DIR=/opt/homemedia
DATA_DIR=/var/lib/homemedia
CONF_DIR=/etc/homemedia
CONF=$CONF_DIR/config.toml
MEDIA_DIR=/srv/media
PORT=4533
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
PKGS=(python3 python3-venv python3-pip ffmpeg avahi-daemon git)
[[ "${SETUP_SHARE:-n}" =~ ^[Yy] ]] && PKGS+=(samba)
apt-get install -y -qq "${PKGS[@]}" >/dev/null

# ---------------------------------------------------------------- user + folders
say "Creating folders…"
id homemedia &>/dev/null || useradd --system --home "$DATA_DIR" --shell /usr/sbin/nologin homemedia
mkdir -p "$DATA_DIR" "$CONF_DIR" "$MEDIA_DIR/music" "$MEDIA_DIR/videos"
chown -R homemedia:homemedia "$DATA_DIR"
if [[ -n "$LOGIN_USER" ]]; then
  chown "$LOGIN_USER":"$LOGIN_USER" "$MEDIA_DIR" "$MEDIA_DIR/music" "$MEDIA_DIR/videos"
fi
chmod 755 "$MEDIA_DIR" "$MEDIA_DIR/music" "$MEDIA_DIR/videos"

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

# ---------------------------------------------------------------- service
say "Setting it to start automatically…"
cat > /etc/systemd/system/homemedia.service <<EOF
[Unit]
Description=homemedia music server
After=network-online.target
Wants=network-online.target

[Service]
User=homemedia
Group=homemedia
Environment=HOMEMEDIA_CONFIG=$CONF
WorkingDirectory=$APP_DIR
ExecStart=$APP_DIR/venv/bin/python -m homemedia
Restart=on-failure
RestartSec=5

[Install]
WantedBy=multi-user.target
EOF
systemctl daemon-reload
systemctl enable homemedia >/dev/null 2>&1
systemctl restart homemedia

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

# ---------------------------------------------------------------- firewall (only if on)
if command -v ufw >/dev/null && ufw status | grep -q "Status: active"; then
  ufw allow $PORT/tcp >/dev/null
  ufw allow Samba >/dev/null 2>&1 || true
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

  Status page (open on your Mac or phone):   http://$HOST:$PORT
                                     or:     http://$IP:$PORT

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
