#!/usr/bin/env bash
# Install and start Fluker (clean-homemedia) on bare-metal Linux Mint
# (Dell Latitude 5410 and similar). Safe to re-run.
#
# One-liner (after GitHub CLI is signed in):
#   gh repo clone ulisesanon/clean-homemedia ~/clean-homemedia && cd ~/clean-homemedia && bash scripts/install-mint.sh
#
# Optional environment variables before running:
#   MEDIA_HOST_PATH=/path/to/videos   # your library folder (default: ./test-media)
#   BIND_ADDRESS=0.0.0.0              # listen on the LAN (default)
#   FLUKER_BRANCH=cursor/living-room-library-ui
#   FLUKER_DIR=~/clean-homemedia

set -euo pipefail

REPO="${FLUKER_REPO:-ulisesanon/clean-homemedia}"
BRANCH="${FLUKER_BRANCH:-cursor/living-room-library-ui}"
INSTALL_DIR="${FLUKER_DIR:-$HOME/clean-homemedia}"
BIND_ADDRESS="${BIND_ADDRESS:-0.0.0.0}"

say() { printf '%s\n' "$*"; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

need_cmd() {
  command -v "$1" >/dev/null 2>&1 || die "Missing command: $1"
}

os_is_linux() {
  [ "$(uname -s)" = "Linux" ]
}

detect_lan_ip() {
  # First non-loopback IPv4 from hostname -I, else empty.
  if command -v hostname >/dev/null 2>&1; then
    hostname -I 2>/dev/null | tr ' ' '\n' | grep -E '^[0-9]+\.' | head -n1 || true
  fi
}

install_packages() {
  say "→ Installing basic packages (curl, git, ca-certificates)…"
  sudo apt-get update -y
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
    ca-certificates curl git gnupg lsb-release
}

ubuntu_codename() {
  # Linux Mint reports its own name (wilma, xia, …). Docker only publishes
  # Ubuntu suites (noble, jammy, …). Prefer UBUNTU_CODENAME from os-release.
  if [ -f /etc/os-release ]; then
    # shellcheck source=/dev/null
    . /etc/os-release
  fi
  if [ -n "${UBUNTU_CODENAME:-}" ]; then
    printf '%s\n' "$UBUNTU_CODENAME"
    return
  fi
  case "${VERSION_CODENAME:-}${VERSION_ID:-}" in
    wilma*|xia*|zara*|22.2*|22.1*|22*) printf 'noble\n' ;;
    virginia*|victoria*|vera*|vanessa*|21*) printf 'jammy\n' ;;
    *) printf '%s\n' "${VERSION_CODENAME:-jammy}" ;;
  esac
}

install_docker() {
  if command -v docker >/dev/null 2>&1 && docker compose version >/dev/null 2>&1; then
    say "→ Docker already installed: $(docker --version)"
    return
  fi

  local codename arch
  codename="$(ubuntu_codename)"
  arch="$(dpkg --print-architecture)"
  say "→ Installing Docker Engine for Ubuntu suite '${codename}' (Mint-safe)…"

  # Drop conflicting distro packages and any half-configured Docker repo
  # left by get.docker.com (often points at Mint's codename → broken deps).
  sudo DEBIAN_FRONTEND=noninteractive apt-get remove -y \
    docker.io docker-doc docker-compose docker-compose-v2 docker-buildx \
    podman-docker containerd runc 2>/dev/null || true
  sudo rm -f /etc/apt/sources.list.d/docker.list \
    /etc/apt/sources.list.d/docker.sources

  sudo install -m 0755 -d /etc/apt/keyrings
  if [ ! -f /etc/apt/keyrings/docker.asc ]; then
    sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg \
      -o /etc/apt/keyrings/docker.asc
    sudo chmod a+r /etc/apt/keyrings/docker.asc
  fi

  printf 'deb [arch=%s signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu %s stable\n' \
    "$arch" "$codename" | sudo tee /etc/apt/sources.list.d/docker.list >/dev/null

  sudo apt-get update -y
  # Skip docker-model-plugin: get.docker.com includes it and it often breaks
  # dependency resolution on Mint.
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -y \
    docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin

  sudo systemctl enable --now docker
  if ! groups | grep -qw docker; then
    say "→ Adding $USER to the docker group…"
    sudo usermod -aG docker "$USER"
    NEED_NEWGRP=1
  fi
}

install_gh() {
  if command -v gh >/dev/null 2>&1; then
    return
  fi
  say "→ Installing GitHub CLI…"
  # Mint / Ubuntu: use the official apt repo when possible.
  if [ -f /etc/os-release ]; then
    # shellcheck source=/dev/null
    . /etc/os-release
  fi
  if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get install -y gh 2>/dev/null || {
      say "  (distro package missing; installing from GitHub apt repo)"
      curl -fsSL https://cli.github.com/packages/githubcli-archive-keyring.gpg \
        | sudo dd of=/usr/share/keyrings/githubcli-archive-keyring.gpg
      sudo chmod go+r /usr/share/keyrings/githubcli-archive-keyring.gpg
      echo "deb [arch=$(dpkg --print-architecture) signed-by=/usr/share/keyrings/githubcli-archive-keyring.gpg] https://cli.github.com/packages stable main" \
        | sudo tee /etc/apt/sources.list.d/github-cli.list >/dev/null
      sudo apt-get update -y
      sudo DEBIAN_FRONTEND=noninteractive apt-get install -y gh
    }
  else
    die "Cannot install gh automatically on this system."
  fi
}

ensure_repo() {
  if [ -f docker-compose.yml ] && [ -f scripts/install-mint.sh ]; then
    REPO_ROOT="$(pwd)"
    say "→ Using existing checkout: $REPO_ROOT"
    return
  fi
  install_gh
  if ! gh auth status >/dev/null 2>&1; then
    say "→ Sign in to GitHub (the repo is private)…"
    gh auth login
  fi
  if [ -d "$INSTALL_DIR/.git" ]; then
    say "→ Repo already at $INSTALL_DIR"
  else
    say "→ Cloning $REPO (branch $BRANCH) into $INSTALL_DIR…"
    mkdir -p "$(dirname "$INSTALL_DIR")"
    gh repo clone "$REPO" "$INSTALL_DIR" -- -b "$BRANCH"
  fi
  cd "$INSTALL_DIR"
  REPO_ROOT="$(pwd)"
}

write_env() {
  if [ -f .env ]; then
    say "→ Keeping existing .env (not overwritten)"
    return
  fi
  local lan_ip host_names media_path password
  lan_ip="$(detect_lan_ip)"
  host_names="${PUBLIC_HOSTNAMES:-}"
  if [ -z "$host_names" ]; then
    if [ -n "$lan_ip" ]; then
      host_names="$lan_ip,$(hostname -s 2>/dev/null || echo dell)"
    else
      host_names="$(hostname -s 2>/dev/null || echo dell)"
    fi
  fi
  media_path="${MEDIA_HOST_PATH:-./test-media}"
  password="$(openssl rand -base64 24 2>/dev/null | tr -d '/+=' | head -c 24)"
  if [ -z "$password" ]; then
    password="change-me-$(date +%s)"
  fi

  cat > .env <<EOF
# Generated by scripts/install-mint.sh — edit and restart if needed.
POSTGRES_PASSWORD=${password}

# Folder with your movies/shows (read-only inside the server).
MEDIA_HOST_PATH=${media_path}

# Everyday home-server settings.
FRONTEND_MODE=production
BIND_ADDRESS=${BIND_ADDRESS}
PUBLIC_HOSTNAMES=${host_names}

# Optional: free key from https://www.themoviedb.org/settings/api
TMDB_API_KEY=

# Optional: Request title (Radarr / Sonarr).
RADARR_URL=
RADARR_API_KEY=
SONARR_URL=
SONARR_API_KEY=
EOF
  say "→ Wrote .env (LAN names: ${host_names})"
  say "  Media folder: ${media_path}"
  say "  Change MEDIA_HOST_PATH in .env if your library lives elsewhere."
}

# If Tailscale is already signed in, fold its MagicDNS name into .env.
sync_tailscale_env_if_present() {
  if ! command -v tailscale >/dev/null 2>&1 && [ ! -x /usr/bin/tailscale ]; then
    return
  fi
  if ! tailscale status >/dev/null 2>&1; then
    say "→ Tailscale is installed but not up yet. Later run:"
    say "    bash scripts/sync-tailscale-env.sh --serve --restart"
    return
  fi
  say "→ Tailscale is up; adding its address to .env…"
  bash "$(pwd)/scripts/sync-tailscale-env.sh" || say "  (skipped: could not read Tailscale name)"
}

start_stack() {
  mkdir -p backups
  local uid
  uid="$(id -u)"
  if [ "$uid" != "1000" ]; then
    say "Note: your user id is $uid (backups expect 1000). If nightly backups fail, see docs/backups.md."
  fi

  if [ "${NEED_NEWGRP:-0}" = "1" ]; then
    say "→ Docker group was just added. Starting with a one-time group refresh…"
    # newgrp only affects this subshell; compose runs inside it.
    sg docker -c "docker compose -f docker-compose.yml -f docker-compose.mint.yml up -d --build"
  else
    docker compose -f docker-compose.yml -f docker-compose.mint.yml up -d --build
  fi
}

print_next() {
  local lan_ip
  lan_ip="$(detect_lan_ip)"
  say ""
  say "============================================================"
  say " Fluker is starting on this computer."
  say " First build can take several minutes."
  say "============================================================"
  say ""
  say "On this Dell:     http://localhost:3000"
  if [ -n "$lan_ip" ]; then
    say "From a phone/TV:  http://${lan_ip}:3000"
  fi
  say ""
  say "Create the first account. The page asks for a setup code:"
  say "  docker compose logs backend | grep -i 'setup code'"
  say ""
  say "Useful commands (from $REPO_ROOT):"
  say "  docker compose -f docker-compose.yml -f docker-compose.mint.yml ps"
  say "  docker compose -f docker-compose.yml -f docker-compose.mint.yml logs -f backend"
  say "  docker compose -f docker-compose.yml -f docker-compose.mint.yml down"
  say ""
  say "Keep this laptop plugged in and set Power → Never sleep when"
  say "plugged in, or the server disappears when the lid closes."
  say "Full guide: docs/install-mint.md"
}

main() {
  os_is_linux || die "This installer is for Linux Mint / Ubuntu on the Dell, not macOS."
  [ "$(id -u)" -ne 0 ] || die "Run as your normal user (not root). The script will ask for sudo when needed."

  NEED_NEWGRP=0
  install_packages
  install_docker
  ensure_repo
  need_cmd docker
  write_env
  sync_tailscale_env_if_present
  start_stack
  print_next
}

main "$@"
