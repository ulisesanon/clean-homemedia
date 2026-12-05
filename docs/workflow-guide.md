# Workflow guide

How to work on the media server day to day with Claude Code and Cursor.
For first-time setup see [install.md](install.md); when something breaks see
[troubleshooting.md](troubleshooting.md).

## Tool roles
- **Claude Code:** multi-file builds, Docker/OrbStack setup, database tables,
  backend (indexer, streamer, watch progress) code, and running tests and checks.
- **Cursor:** browsing files, viewing the app in the browser, and small visual
  or layout tweaks.

## The daily loop
1. **One slice at a time.** Ask for one clear piece of work per task. The build
   order is in [CLAUDE.md](../CLAUDE.md).
2. **Say what "done" looks like.** Name the files or behavior to change and the
   check that proves it works (a command, an API answer, or what the page shows).
3. **Reset between unrelated tasks.** Use `/clear` when switching topics or after
   several failed fixes, so old context doesn't confuse the next task.
4. **Report exact errors.** Paste the full error message or log instead of "it's broken".

## Running the server (from the repository folder)

| What | Command |
|---|---|
| Start (first time, or after pulling changes) | `docker compose up --build --force-recreate` |
| Start in the background | `docker compose up -d` |
| See what's running | `docker compose ps` |
| Watch the logs | `docker compose logs -f` |
| Restart the backend after code changes | `docker compose restart backend` |
| Install new frontend packages | `docker compose run --rm frontend npm install` |
| Stop | `docker compose down` |

⚠️ `docker compose down -v` also **erases the database** (catalog and watch progress).

## How the setup fits together
- **Backend image:** `fedora:45`, with Python, and full FFmpeg from RPM Fusion
  (`rpmfusion-free-release-45`, then one
  `dnf -y --refresh swap --allowerasing ffmpeg-free ffmpeg`).
- **Hardware transcoding:** `TRANSCODE_HW_ACCEL=none` on the Mac (OrbStack
  containers can't use the GPU). `vaapi` or `nvenc` are only for a Linux server.
- **Your videos:** mounted into the backend at `/media`, **read-only** (`:ro`),
  so the server can never change or delete them. By default that's the
  `test-media` folder; set `MEDIA_HOST_PATH` to use another folder.

## Git checkpoints
- After each working slice or feature, ask Claude Code to commit and push with a
  clear message.
- If a later change breaks things and is hard to fix cleanly, go back to the last
  working commit instead of piling on workarounds.
