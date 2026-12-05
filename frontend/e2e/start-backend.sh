#!/usr/bin/env bash
# Starts the backend for the browser tests (Playwright runs this for you; see
# playwright.config.ts and docs/checks.md).
#
#  1. Makes two short test videos with FFmpeg (once; kept in e2e/.run/media).
#  2. Empties the test database, so every run starts with "no accounts yet".
#  3. Runs the backend directly (no Docker), with its log copied into
#     e2e/.run/backend.log: the tests read the setup code from there, the same
#     way a person reads it from "docker compose logs backend".
#
# Needs: Python with backend/requirements.txt installed, FFmpeg, and a
# PostgreSQL with a database whose name ends in "_e2e" (it is wiped!).
set -euo pipefail

here="$(cd "$(dirname "$0")" && pwd)"
backend="$(cd "$here/../../backend" && pwd)"
run="$here/.run"
python="${PYTHON:-python3}"
# A relative path (like ../backend/.venv/bin/python) must keep working after
# the "cd" below.
case "$python" in */*) python="$(cd "$(dirname "$python")" && pwd)/$(basename "$python")" ;; esac
export E2E_DATABASE_URL="${E2E_DATABASE_URL:-postgresql+psycopg://mediauser@localhost:5432/mediaserver_e2e}"

mkdir -p "$run/media" "$run/cache"
rm -rf "$run/cache"/*

# 60-second clips: small H.264 + AAC MP4s (play "Direct" in Chromium).
make_clip() {
  local file="$run/media/$1.mp4"
  [ -s "$file" ] && return
  ffmpeg -loglevel error -y \
    -f lavfi -i "testsrc=duration=60:size=320x180:rate=24" \
    -f lavfi -i "sine=frequency=440:duration=60" \
    -c:v libx264 -preset veryfast -pix_fmt yuv420p -g 48 \
    -c:a aac -b:a 64k -shortest -movflags +faststart "$file.tmp.mp4"
  mv "$file.tmp.mp4" "$file"
}
make_clip "Alpha Test (2020)"
make_clip "Beta Test (2021)"

# Empty the database (tables, sequences, everything). Refuses any database
# whose name doesn't end in "_e2e", so the real one can never be wiped.
"$python" - <<'PY'
import os
import sys

from sqlalchemy import create_engine, text
from sqlalchemy.engine import make_url

url = make_url(os.environ["E2E_DATABASE_URL"])
if not (url.database or "").endswith("_e2e"):
    sys.exit(f"refusing to wipe {url.database!r}: the browser tests' database name must end in _e2e")
with create_engine(url).begin() as conn:
    # Checked again on the connection itself (a "?dbname=" in the address
    # would otherwise connect somewhere else than the name above says).
    current = conn.execute(text("SELECT current_database()")).scalar_one()
    if not current.endswith("_e2e"):
        sys.exit(f"refusing to wipe {current!r}: the browser tests' database name must end in _e2e")
    conn.execute(text("DROP SCHEMA public CASCADE"))
    conn.execute(text("CREATE SCHEMA public"))
PY

cd "$backend"
export DATABASE_URL="$E2E_DATABASE_URL"
export MEDIA_DIR="$run/media"
export TRANSCODE_CACHE_DIR="$run/cache"
export TRANSCODE_HW_ACCEL=none
export LIBRARY_RESCAN_SECONDS=600
# No outside services in tests.
export TMDB_API_KEY="" LIVE_TV_M3U_URL="" LIVE_TV_XMLTV_URL=""
export PYTHONUNBUFFERED=1
"$python" -m uvicorn app.main:app --host 127.0.0.1 --port 8000 2>&1 | tee "$run/backend.log"
