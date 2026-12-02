#!/usr/bin/env bash
# Optional add-on: Radarr (movies) and Sonarr (TV) as LIBRARY MANAGERS for
# media you already own. They identify, rename and organise files you add,
# fetch details, and track your collection. No indexers or download clients
# are installed or configured. See docs/ARR.md.
#
#   sudo ./install-arr.sh
#
# Run it after ./install.sh. Safe to run again.
set -euo pipefail

CONF=/etc/homemedia/config.toml
MEDIA_GROUP=media
# Official download links (the same ones Radarr's and Sonarr's own install scripts use).
RADARR_URL="https://radarr.servarr.com/v1/update/master/updatefile?os=linux&runtime=netcore&arch=x64"
SONARR_URL="https://services.sonarr.tv/v1/download/main/latest?version=4&os=linux&arch=x64"

say()  { printf '\n\033[1;34m==>\033[0m \033[1m%s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m%s\033[0m\n' "$*"; exit 1; }

[[ $EUID -eq 0 ]] || die "Please run with sudo:  sudo ./install-arr.sh"
[[ -f $CONF ]] || die "Install homemedia first:  sudo ./install.sh"
[[ "$(uname -m)" == "x86_64" ]] || die "This add-on supports 64-bit Intel/AMD laptops only."

# The folders come from homemedia's settings, so this keeps working if the
# videos live on an external drive or somewhere other than the default.
setting() { HOMEMEDIA_CONFIG="$CONF" PYTHONPATH=/opt/homemedia /opt/homemedia/venv/bin/python -m homemedia.config "$1"; }
VIDEOS="$(setting videos_dir)" || die "Couldn't read the videos folder from $CONF. Run  sudo ./install.sh  again first."
INBOX="$(setting inbox_dir)"
[[ -n "$VIDEOS" && -n "$INBOX" ]] || die "Couldn't read the folders from $CONF."
# Radarr and Sonarr run with home folders hidden from them (ProtectHome), a
# safety setting we keep, so they can't use media folders inside /home or /root.
for pair in "videos_dir:$VIDEOS" "inbox_dir:$INBOX"; do
  case "${pair#*:}" in
    /home/*|/root/*|/home|/root)
      die "Radarr and Sonarr can't use folders inside /home or /root, but $CONF sets ${pair%%:*} = ${pair#*:}. Move it (for example to /srv/media) and run this again." ;;
  esac
done

LOGIN_USER="${SUDO_USER:-}"
[[ -n "$LOGIN_USER" && "$LOGIN_USER" != "root" ]] || LOGIN_USER="$(logname 2>/dev/null || true)"

# ---------------------------------------------------------------- questions (asked first, before the long steps)
INSTALL_RADARR=y INSTALL_SONARR=y
read -rp "Install Radarr (movies)? [Y/n]: " a </dev/tty || true; [[ "${a:-y}" =~ ^[Yy] ]] || INSTALL_RADARR=n
read -rp "Install Sonarr (TV shows)? [Y/n]: " a </dev/tty || true; [[ "${a:-y}" =~ ^[Yy] ]] || INSTALL_SONARR=n
[[ $INSTALL_RADARR == y || $INSTALL_SONARR == y ]] || { echo "Nothing to install."; exit 0; }

# ---------------------------------------------------------------- packages
say "Installing what Radarr and Sonarr need…"
export DEBIAN_FRONTEND=noninteractive
apt-get update -qq
apt-get install -y -qq curl sqlite3 mediainfo >/dev/null
# .NET needs ICU; the package name depends on the Ubuntu version.
if ! ldconfig -p | grep -q libicuuc; then
  apt-get install -y -qq libicu74 >/dev/null 2>&1 || apt-get install -y -qq libicu-dev >/dev/null
fi

# ---------------------------------------------------------------- shared group and folders
# Radarr and Sonarr move files into the videos folder; homemedia reads them; you
# add files through the shared folder. A shared "media" group lets all of them
# work on the same files.
say "Setting up folders and permissions…"
getent group "$MEDIA_GROUP" >/dev/null || groupadd --system "$MEDIA_GROUP"
for u in radarr sonarr; do
  id "$u" &>/dev/null || useradd --system --home "/var/lib/$u" --shell /usr/sbin/nologin "$u"
done
for u in radarr sonarr homemedia ${LOGIN_USER:+"$LOGIN_USER"}; do
  usermod -aG "$MEDIA_GROUP" "$u"
done
mkdir -p "$VIDEOS/Movies" "$VIDEOS/TV Shows" "$INBOX/movies" "$INBOX/tv"
owners_ok() { PYTHONPATH=/opt/homemedia python3 -m homemedia.drive owners-ok "$1"; }
for dir in "$VIDEOS" "$INBOX"; do
  if owners_ok "$dir"; then
    # Group-writable for the media group; new files and folders inherit the group.
    if ! { chgrp -R "$MEDIA_GROUP" "$dir" && chmod -R g+rwX "$dir" && find "$dir" -type d -exec chmod g+s {} +; }; then
      warn "Couldn't set permissions on $dir everywhere; some files may not import."
    fi
  else
    # exFAT/NTFS/FAT drives (from Windows or a Mac) have no owners or permissions.
    # install.sh mounts them so everything on them belongs to the media group.
    echo "  $dir is on a Windows/Mac-formatted drive: permissions come from how it's"
    echo "  mounted, so there's nothing to change here."
  fi
done

# The shared folder: new files group-writable and in the media group.
if [[ -f /etc/samba/smb.conf ]] && grep -q '^\[media\]' /etc/samba/smb.conf; then
  section() { sed -n '/^\[media\]/,/^\[/p' /etc/samba/smb.conf; }
  sed -i '/^\[media\]/,/^\[/ s/^\(\s*create mask\s*=\s*\).*/\10664/' /etc/samba/smb.conf
  sed -i '/^\[media\]/,/^\[/ s/^\(\s*directory mask\s*=\s*\).*/\12775/' /etc/samba/smb.conf
  section | grep -q "force group" || sed -i "/^\[media\]/a\   force group = $MEDIA_GROUP" /etc/samba/smb.conf
  systemctl restart smbd 2>/dev/null || true
fi

# ---------------------------------------------------------------- download and install
install_app() {  # Name url port
  local name=$1 url=$2 lower tmp
  lower="$(echo "$name" | tr '[:upper:]' '[:lower:]')"
  if [[ -x "/opt/$name/$name" ]]; then
    say "$name is already installed (it updates itself from its own settings page)."
    return
  fi
  say "Downloading $name…"
  tmp="$(mktemp -d)"
  if ! curl -fsSL --retry 3 -o "$tmp/$lower.tar.gz" "$url"; then
    rm -rf "$tmp"; die "Couldn't download $name. Check the internet connection and try again."
  fi
  tar -tzf "$tmp/$lower.tar.gz" >/dev/null 2>&1 || { rm -rf "$tmp"; die "The $name download looks damaged. Try again."; }
  tar -xzf "$tmp/$lower.tar.gz" -C /opt
  rm -rf "$tmp"
  [[ -x "/opt/$name/$name" ]] || die "$name didn't unpack as expected."
  # Owned by its own user so its built-in updater works.
  chown -R "$lower:$lower" "/opt/$name"
}

write_service() {  # Name
  local name=$1 lower
  lower="$(echo "$name" | tr '[:upper:]' '[:lower:]')"
  mkdir -p "/var/lib/$lower"
  chown "$lower:$lower" "/var/lib/$lower"
  chmod 750 "/var/lib/$lower"
  cat > "/etc/systemd/system/$lower.service" <<EOF
[Unit]
Description=$name (library manager for homemedia)
After=network-online.target
Wants=network-online.target

[Service]
User=$lower
Group=$MEDIA_GROUP
UMask=0002
Type=simple
ExecStart=/opt/$name/$name -nobrowser -data=/var/lib/$lower
TimeoutStopSec=20
KillMode=process
Restart=on-failure
NoNewPrivileges=yes
PrivateTmp=yes
ProtectSystem=full
ProtectHome=yes
ProtectKernelTunables=yes
ProtectKernelModules=yes
ProtectControlGroups=yes

[Install]
WantedBy=multi-user.target
EOF
}

PORTS=()
if [[ $INSTALL_RADARR == y ]]; then install_app Radarr "$RADARR_URL"; write_service Radarr; PORTS+=(7878); fi
if [[ $INSTALL_SONARR == y ]]; then install_app Sonarr "$SONARR_URL"; write_service Sonarr; PORTS+=(8989); fi

systemctl daemon-reload
[[ $INSTALL_RADARR == y ]] && { systemctl enable radarr >/dev/null 2>&1; systemctl restart radarr; }
[[ $INSTALL_SONARR == y ]] && { systemctl enable sonarr >/dev/null 2>&1; systemctl restart sonarr; }
# homemedia picks up its new group membership on restart.
systemctl restart homemedia

# ---------------------------------------------------------------- firewall
if command -v ufw >/dev/null; then
  say "Allowing Radarr/Sonarr through the firewall (home network and Tailscale only)…"
  RANGES=(10.0.0.0/8 172.16.0.0/12 192.168.0.0/16)
  for p in "${PORTS[@]}"; do
    for src in "${RANGES[@]}"; do
      ufw allow from "$src" to any port "$p" proto tcp comment "homemedia add-on: library manager" >/dev/null 2>&1 || true
    done
    ufw allow in on tailscale0 to any port "$p" proto tcp comment "homemedia add-on: library manager (Tailscale)" >/dev/null 2>&1 || true
  done
fi

# ---------------------------------------------------------------- done
sleep 5
HOST="$(hostname).local"
say "All done."
report() {  # name port label
  if systemctl is-active --quiet "$1"; then echo "  $3  http://$HOST:$2"
  else warn "  ${3%%:*} didn't start: sudo journalctl -u $1 -n 50"; fi
}
if [[ $INSTALL_RADARR == y ]]; then report radarr 7878 "Radarr (movies):"; fi
if [[ $INSTALL_SONARR == y ]]; then report sonarr 8989 "Sonarr (TV):    "; fi
cat <<EOF

  Next: open each one and follow "First-time setup" in docs/ARR.md
  (set a login, point it at your library, paste the naming scheme).

  Folders to use in Radarr and Sonarr:
     Radarr root folder:   $VIDEOS/Movies
     Sonarr root folder:   $VIDEOS/TV Shows
     Inbox for new rips:   $INBOX/movies  and  $INBOX/tv

  Drop new rips into the inbox, then import them in Radarr or Sonarr.
  They're renamed and moved into your library, and homemedia picks them up.
EOF
if [[ -n "$LOGIN_USER" ]]; then
  echo
  echo "  $LOGIN_USER was added to the media group. Log out and back in (or reconnect"
  echo "  the shared folder) for that to take effect."
fi
echo
