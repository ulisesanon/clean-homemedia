# Custom Media Server

A self-hosted media server with its own web player, built step by step in
small working pieces ("slices"). Free and open-source tools only, no subscriptions.

👉 **New here? Follow the [installation guide](docs/INSTALL.md)** to run it on your Mac.

## What's in it

| Part | What it is |
|---|---|
| `db` | PostgreSQL database (the catalog and watch progress will live here) |
| `backend/` | Python (FastAPI) server, with FFmpeg for video |
| `frontend/` | Web page (Next.js) at <http://localhost:3000> |
| `test-media/` | Drop short test videos here; they're never uploaded to GitHub |
| `livetv/` | Optional Live TV playlist and guide files (see [livetv/README.md](livetv/README.md)) |

All three run together with `docker compose up --build`.

## Status

**Slice 1 built.** The three services start, the backend answers its health
check at <http://localhost:8000/health>, the **Scan Media** button indexes the
videos in the media folder (length, picture size, codecs) into the PostgreSQL
catalog, and each video plays in a dark, tvOS-inspired web player, either
directly (with seeking) or converted by FFmpeg to HLS. The player remembers
where you stopped and resumes there.

**Slice 2 (Live TV) built.** Point the server at your channel playlist (M3U)
and programme guide (XMLTV), press **Refresh Guide**, and the **Live TV**
section lists your channels with what's on now and next; picking one plays it
(the backend relays the stream). Setup: [livetv/README.md](livetv/README.md).
The Sonarr part of Slice 2 isn't built yet.

**Watch Party backend built** (no web page for it yet). Start a room for a
video, share its 6-character invite code, and everyone connected stays in
step: play, pause and seek are saved in PostgreSQL and pushed to the whole
room instantly over a WebSocket (`/api/watchparty/...`).

The full build order is in [CLAUDE.md](CLAUDE.md).

## Docs

- [Installation guide](docs/INSTALL.md)
- [Workflow guide](docs/workflow-guide.md)
- [Troubleshooting](docs/troubleshooting.md)
