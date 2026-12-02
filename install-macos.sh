#!/usr/bin/env bash
# homemedia installer for macOS (Intel or Apple Silicon).
#
#   bash install-macos.sh
#
# BACKUP OPTION: the main server is Ubuntu (install.sh). This script has been
# syntax-checked but not yet run on a real Mac.
#
# Run it from Terminal on the Mac that will be the server, while logged in as
# the person who uses that Mac. Safe to run again: re-running updates the code
# and restarts the server, keeping your settings and library.
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$HOME/Library/Application Support/homemedia"
CONF="$APP_DIR/config.toml"
LOG_DIR="$HOME/Library/Logs"
AGENT="$HOME/Library/LaunchAgents/com.homemedia.server.plist"
LABEL="com.homemedia.server"
PORT=4533

say()  { printf '\n\033[1;34m==>\033[0m \033[1m%s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m%s\033[0m\n' "$*"; }
die()  { printf '\033[1;31m%s\033[0m\n' "$*"; exit 1; }

[[ "$(uname -s)" == "Darwin" ]] || die "This installer is for macOS. On Ubuntu, use: sudo ./install.sh"
[[ $EUID -ne 0 ]] || die "Run this without sudo:  bash install-macos.sh  (it asks for your password when it needs it)"

MACOS_VERSION="$(sw_vers -productVersion)"
ARCH="$(uname -m)"
say "Found macOS $MACOS_VERSION on $( [[ $ARCH == arm64 ]] && echo 'Apple Silicon' || echo 'Intel' )"

# Homebrew lives in different places on Intel and Apple Silicon.
export PATH="/opt/homebrew/bin:/usr/local/bin:$PATH"
HAVE_BREW=0
command -v brew >/dev/null 2>&1 && HAVE_BREW=1

# ---------------------------------------------------------------- Python 3.11+
find_python() {
  local c
  for c in python3.13 python3.12 python3.11 \
           /Library/Frameworks/Python.framework/Versions/3.13/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/3.12/bin/python3 \
           /Library/Frameworks/Python.framework/Versions/3.11/bin/python3 \
           python3; do
    if command -v "$c" >/dev/null 2>&1 && \
       "$c" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' 2>/dev/null; then
      command -v "$c"; return 0
    fi
  done
  return 1
}

PY="$(find_python || true)"
if [[ -z "$PY" ]]; then
  if [[ $HAVE_BREW -eq 1 ]]; then
    say "Installing Python with Homebrew…"
    brew install python@3.12
    PY="$(find_python || true)"
  fi
fi
if [[ -z "$PY" ]]; then
  cat <<EOF

homemedia needs Python 3.11 or newer, and this Mac doesn't have it yet.

  1. Open https://www.python.org/downloads/macos/ in Safari.
  2. Download the newest "macOS 64-bit universal2 installer" that supports
     macOS $MACOS_VERSION, and install it.
  3. Run this installer again:  bash install-macos.sh

EOF
  exit 1
fi
say "Using Python: $PY ($("$PY" --version))"

# ---------------------------------------------------------------- ffmpeg (optional)
FFMPEG="$(command -v ffmpeg || true)"
if [[ -z "$FFMPEG" && $HAVE_BREW -eq 1 ]]; then
  say "Installing ffmpeg (for converting video and music)…"
  brew install ffmpeg && FFMPEG="$(command -v ffmpeg || true)"
fi
if [[ -z "$FFMPEG" ]]; then
  warn "ffmpeg isn't installed. Music and video still play; converting files for"
  warn "cellular streaming stays off until ffmpeg is installed (see docs/SETUP-MAC.md)."
fi

# ---------------------------------------------------------------- questions
FIRST_INSTALL=0
[[ -f "$CONF" ]] || FIRST_INSTALL=1
if [[ $FIRST_INSTALL -eq 1 ]]; then
  say "A few quick questions."
  echo "Where should your music and videos live?"
  echo "  Press Enter for a folder in your home folder: $HOME/homemedia"
  VOLS=()
  for v in /Volumes/*; do
    # The Mac's own disk shows up in /Volumes as a shortcut (symlink); skip it.
    [[ -d "$v" && ! -L "$v" ]] && VOLS+=("$(basename "$v")")
  done
  if [[ ${#VOLS[@]} -gt 0 ]]; then
    echo "  Or type the number of an external drive:"
    for i in "${!VOLS[@]}"; do echo "    $((i+1)). ${VOLS[$i]}"; done
  fi
  read -rp "Your choice [Enter = home folder]: " CHOICE
  if [[ -n "$CHOICE" && "$CHOICE" =~ ^[0-9]+$ && $CHOICE -ge 1 && $CHOICE -le ${#VOLS[@]} ]]; then
    MEDIA_DIR="/Volumes/${VOLS[$((CHOICE-1))]}/homemedia"
  else
    MEDIA_DIR="$HOME/homemedia"
  fi
  read -rp "Pick a username for the music app [me]: " HM_USER
  HM_USER="${HM_USER:-me}"
  while true; do
    read -rsp "Pick a password: " HM_PASS; echo
    read -rsp "Type it again: " HM_PASS2; echo
    [[ -n "$HM_PASS" && "$HM_PASS" == "$HM_PASS2" ]] && break
    warn "Passwords were empty or didn't match. Try again."
  done
fi

# ---------------------------------------------------------------- code
say "Installing homemedia…"
mkdir -p "$APP_DIR" "$LOG_DIR"
rm -rf "$APP_DIR/homemedia"
cp -R "$SRC_DIR/homemedia" "$SRC_DIR/requirements.txt" "$APP_DIR/"
# A venv made by an older Python is replaced.
if [[ -x "$APP_DIR/venv/bin/python" ]] && \
   ! "$APP_DIR/venv/bin/python" -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)'; then
  rm -rf "$APP_DIR/venv"
fi
[[ -d "$APP_DIR/venv" ]] || "$PY" -m venv "$APP_DIR/venv"
"$APP_DIR/venv/bin/pip" install -q --upgrade pip
"$APP_DIR/venv/bin/pip" install -q -r "$APP_DIR/requirements.txt"

# ---------------------------------------------------------------- config
if [[ $FIRST_INSTALL -eq 1 ]]; then
  mkdir -p "$MEDIA_DIR/music" "$MEDIA_DIR/videos"
  q() { "$PY" -c 'import json,sys; print(json.dumps(sys.argv[1]))' "$1"; }
  cat > "$CONF" <<EOF
# homemedia settings. After editing, restart homemedia:
#   launchctl kickstart -k gui/\$(id -u)/$LABEL
music_dir = $(q "$MEDIA_DIR/music")
videos_dir = $(q "$MEDIA_DIR/videos")
data_dir = $(q "$APP_DIR/data")
username = $(q "$HM_USER")
password = $(q "$HM_PASS")
port = $PORT
# How often to look for new files, in minutes (0 = only at startup / on demand)
scan_interval_minutes = 15
server_name = "homemedia"
EOF
  chmod 600 "$CONF"
fi

# ---------------------------------------------------------------- background service
say "Setting it to start automatically…"
mkdir -p "$(dirname "$AGENT")"
cat > "$AGENT" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array>
    <string>$APP_DIR/venv/bin/python</string>
    <string>-m</string>
    <string>homemedia</string>
  </array>
  <key>WorkingDirectory</key><string>$APP_DIR</string>
  <key>EnvironmentVariables</key>
  <dict>
    <key>HOMEMEDIA_CONFIG</key><string>$CONF</string>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>10</integer>
  <!-- Keep macOS from slowing it down when it's in the background. -->
  <key>ProcessType</key><string>Interactive</string>
  <key>StandardOutPath</key><string>$LOG_DIR/homemedia.log</string>
  <key>StandardErrorPath</key><string>$LOG_DIR/homemedia.log</string>
</dict>
</plist>
EOF
launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
launchctl bootstrap "gui/$(id -u)" "$AGENT"

# ---------------------------------------------------------------- never sleep
say "Keeping the Mac awake, even with the lid closed (asks for your Mac password)…"
# sleep 0: never sleep. disablesleep 1: stay awake with the lid closed.
# autorestart 1: turn back on after a power cut. The screen still turns off.
if sudo pmset -a sleep 0 disksleep 0 displaysleep 10 disablesleep 1 autorestart 1 2>/dev/null; then
  :
else
  sudo pmset -a sleep 0 disksleep 0 displaysleep 10 autorestart 1
  warn "This Mac doesn't support staying awake with the lid closed. Leave the lid open"
  warn "(the screen still turns itself off)."
fi

# ---------------------------------------------------------------- done
sleep 3
HOST="$(scutil --get LocalHostName 2>/dev/null || hostname -s).local"
if curl -s -o /dev/null "http://127.0.0.1:$PORT/rest/ping"; then
  say "All done! homemedia is running."
else
  warn "homemedia didn't start. See what went wrong with:"
  warn "  tail -n 50 \"$LOG_DIR/homemedia.log\""
  exit 1
fi
MUSIC_DIR="$("$PY" -c 'import sys,tomllib; print(tomllib.load(open(sys.argv[1],"rb"))["music_dir"])' "$CONF")"
VIDEOS_DIR="$("$PY" -c 'import sys,tomllib,pathlib; c=tomllib.load(open(sys.argv[1],"rb")); print(c.get("videos_dir", str(pathlib.Path(c["music_dir"]).parent/"videos")))' "$CONF")"
cat <<EOF

  Status page:        http://localhost:$PORT   (or http://$HOST:$PORT from other devices)

  Put your files here (drag them in with Finder):
     Music:   $MUSIC_DIR
     Videos:  $VIDEOS_DIR

  In Amperfy on your iPhone:
     Server URL:  http://$HOST:$PORT
     Username / password:  the ones you picked

  If macOS asks whether "python" may accept incoming network connections,
  click Allow, or your phone can't connect.
EOF
if [[ "$MUSIC_DIR" == /Volumes/* ]]; then
cat <<EOF

  Your media is on an external drive. If the status page shows 0 songs after
  you've added music, macOS may be blocking access: see "External drive" in
  docs/SETUP-MAC.md.
EOF
fi
echo
