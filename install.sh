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
PKGS=(python3 python3-venv python3-pip ffmpeg avahi-daemon git ufw unattended-upgrades)
[[ "${SETUP_SHARE:-n}" =~ ^[Yy] ]] && PKGS+=(samba)
apt-get install -y -qq "${PKGS[@]}" >/dev/null

# ---------------------------------------------------------------- user + folders
say "Creating folders…"
id homemedia &>/dev/null || useradd --system --home "$DATA_DIR" --shell /usr/sbin/nologin homemedia
mkdir -p "$DATA_DIR" "$CONF_DIR" "$MEDIA_DIR/music" "$MEDIA_DIR/videos"
chown -R homemedia:homemedia "$DATA_DIR"
chmod 750 "$DATA_DIR"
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
