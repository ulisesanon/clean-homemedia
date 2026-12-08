#!/usr/bin/env bash
# Add this machine's Tailscale HTTPS name to .env (PUBLIC_HOSTNAMES)
# and turn on COOKIE_SECURE. Safe to re-run.
#
# Usage (from the project folder, or anywhere):
#   bash scripts/sync-tailscale-env.sh
#   bash scripts/sync-tailscale-env.sh --serve     # also start tailscale serve
#   bash scripts/sync-tailscale-env.sh --restart   # restart Fluker after updating .env
#
# Optional: FLUKER_DIR=~/clean-homemedia

set -euo pipefail

say() { printf '%s\n' "$*"; }
die() { printf 'Error: %s\n' "$*" >&2; exit 1; }

DO_SERVE=0
DO_RESTART=0
for arg in "$@"; do
  case "$arg" in
    --serve) DO_SERVE=1 ;;
    --restart) DO_RESTART=1 ;;
    -h|--help)
      sed -n '2,12p' "$0"
      exit 0
      ;;
    *) die "Unknown option: $arg (use --serve and/or --restart)" ;;
  esac
done

find_repo() {
  if [ -f .env ] || [ -f docker-compose.yml ]; then
    pwd
    return
  fi
  if [ -n "${FLUKER_DIR:-}" ] && [ -d "$FLUKER_DIR" ]; then
    printf '%s\n' "$FLUKER_DIR"
    return
  fi
  if [ -d "$HOME/clean-homemedia" ]; then
    printf '%s\n' "$HOME/clean-homemedia"
    return
  fi
  die "Can't find the project folder. cd into it, or set FLUKER_DIR."
}

tailscale_bin() {
  if command -v tailscale >/dev/null 2>&1; then
    command -v tailscale
    return
  fi
  # Common paths when the CLI isn't on PATH for a normal user.
  for p in /usr/bin/tailscale /usr/local/bin/tailscale; do
    if [ -x "$p" ]; then
      printf '%s\n' "$p"
      return
    fi
  done
  die "Tailscale is not installed. Install it from https://tailscale.com/download then run: sudo tailscale up"
}

tailscale_dns_name() {
  local bin="$1" raw
  # Needs Tailscale signed in. DNSName looks like "dell.tail1234.ts.net."
  raw="$("$bin" status --json 2>/dev/null)" || die "Tailscale isn't running or isn't signed in. Run: sudo tailscale up"
  printf '%s' "$raw" | python3 -c '
import json, sys
data = json.load(sys.stdin)
name = (data.get("Self") or {}).get("DNSName") or ""
name = name.rstrip(".").strip().lower()
if not name:
    sys.exit(2)
print(name)
' || die "Could not read this machine's Tailscale name. Is MagicDNS on in the Tailscale admin site?"
}

upsert_env() {
  local file="$1" key="$2" value="$3"
  local tmp
  tmp="$(mktemp)"
  if [ -f "$file" ] && grep -q "^${key}=" "$file"; then
    # Replace the existing line; keep everything else.
    awk -v k="$key" -v v="$value" '
      BEGIN { done = 0 }
      index($0, k "=") == 1 && !done { print k "=" v; done = 1; next }
      { print }
      END { if (!done) print k "=" v }
    ' "$file" > "$tmp"
  elif [ -f "$file" ]; then
    cat "$file" > "$tmp"
    printf '\n%s=%s\n' "$key" "$value" >> "$tmp"
  else
    printf '%s=%s\n' "$key" "$value" > "$tmp"
  fi
  mv "$tmp" "$file"
}

merge_hostname() {
  local file="$1" host="$2"
  local current merged
  current=""
  if [ -f "$file" ] && grep -q "^PUBLIC_HOSTNAMES=" "$file"; then
    current="$(grep "^PUBLIC_HOSTNAMES=" "$file" | head -n1 | cut -d= -f2-)"
  fi
  merged="$(
    printf '%s\n' "$current" "$host" | tr ',' '\n' | sed 's/^[[:space:]]*//;s/[[:space:]]*$//' \
      | awk 'NF && !seen[tolower($0)]++' | paste -sd, -
  )"
  upsert_env "$file" "PUBLIC_HOSTNAMES" "$merged"
}

REPO_ROOT="$(find_repo)"
cd "$REPO_ROOT"
ENV_FILE="$REPO_ROOT/.env"
TS="$(tailscale_bin)"
NAME="$(tailscale_dns_name "$TS")"

say "→ Tailscale name: $NAME"
say "→ Updating $ENV_FILE"

merge_hostname "$ENV_FILE" "$NAME"
upsert_env "$ENV_FILE" "COOKIE_SECURE" "true"

say "→ PUBLIC_HOSTNAMES=$(grep "^PUBLIC_HOSTNAMES=" "$ENV_FILE" | head -n1 | cut -d= -f2-)"
say "→ COOKIE_SECURE=true"

if [ "$DO_SERVE" = "1" ]; then
  say "→ Starting Tailscale HTTPS serve (page :3000, API :8000)…"
  # serve needs root on Linux for ports 443/8000 certificates.
  if [ "$(id -u)" -eq 0 ]; then
    "$TS" serve --bg 3000
    "$TS" serve --bg --https=8000 8000
  else
    sudo "$TS" serve --bg 3000
    sudo "$TS" serve --bg --https=8000 8000
  fi
  say "→ Friends open: https://${NAME}"
fi

if [ "$DO_RESTART" = "1" ]; then
  say "→ Restarting Fluker so it picks up .env…"
  if [ -f docker-compose.mint.yml ]; then
    docker compose -f docker-compose.yml -f docker-compose.mint.yml up -d
  else
    docker compose up -d
  fi
fi

say ""
say "Done. After Tailscale serve is on, share: https://${NAME}"
say "If you didn't pass --restart, run:"
if [ -f docker-compose.mint.yml ]; then
  say "  docker compose -f docker-compose.yml -f docker-compose.mint.yml up -d"
else
  say "  docker compose up -d"
fi
