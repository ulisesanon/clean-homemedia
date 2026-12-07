# Custom Media Server

A self-hosted media server with its own web player, built step by step in
small working pieces ("slices"). Free and open-source tools only, no subscriptions.

👉 **New here? Start with the [installation guide](docs/install.md).** There's a
one-step installer for each system: [Windows 11](docs/install-windows.md) (the
Razer), [Linux](docs/install-linux.md) and [Mac](docs/install-mac.md). No
graphics card? It still works: see [docs/no-gpu.md](docs/no-gpu.md).

## What's in it

| Part | What it is |
|---|---|
| `db` | PostgreSQL database (accounts, the catalog and watch progress) |
| `backend/` | Python (FastAPI) server, with FFmpeg for video |
| `frontend/` | Web page (Next.js) at <http://localhost:3000> |
| `test-media/` | Drop short test videos here; they're never uploaded to GitHub |
| `livetv/` | Optional Live TV playlist and guide files (see [livetv/README.md](livetv/README.md)) |
| `backup/` | Nightly database backup (see [docs/backups.md](docs/backups.md)) |
| `install.sh`, `install-windows.ps1` | The installers (see [docs/install.md](docs/install.md)) |

The database, backend, web page and backup run together with `docker compose up -d`.

## Status

What it does now:

- **Library that keeps itself up to date.** Put videos in the media folder and
  they appear by themselves (no Scan button). Movies and TV shows are told
  apart from their file names; shows are grouped into seasons and episodes.
- **Posters and details** (description, year, genres, cast, rating, age
  rating, trailer) from TMDB, with a free TMDB key.
- **Search** for anything: titles in your library, and titles you don't have
  yet with a **Request title** button that sends them to Radarr (movies) or
  Sonarr (shows) to download. They show up in the library when they arrive.
- **Watching:** original file or converted copy, resume where you stopped,
  subtitles (inside the file or next to it), audio language, quality for slow
  connections, chapters, Skip intro, next episode with a countdown, AirPlay
  in Safari. Continue Watching and Recently Added on the home page; mark
  watched/unwatched, hide, sort and filter by genre; "Pick something for me"
  and "More like this".
- **Everyone has their own profile** (sign-in, own progress), with kids'
  profiles that only see titles rated for their age.
- **Live TV** from your own channel playlist (M3U) and guide (XMLTV).
- **Watch Party:** watch together in step, with a 6-letter invite code.
- **Phones and tablets:** works in their browser and can be installed like an
  app ("Add to Home Screen"). With an NVIDIA graphics card (the Razer) conversions
  use the card; elsewhere they use the processor
  ([docs/no-gpu.md](docs/no-gpu.md)).

Not built yet: Chromecast, native phone/TV apps, Infuse handoff, chat in
Watch Party, and automatic quality switching while playing (you pick the
quality).

The full build order is in [CLAUDE.md](CLAUDE.md).

## Docs

- [Installation guide](docs/install.md): [Windows](docs/install-windows.md), [Linux](docs/install-linux.md), [Mac](docs/install-mac.md)
- [Running without a graphics card](docs/no-gpu.md)
- [Workflow guide](docs/workflow-guide.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Keeping it secure](docs/security.md)
- [Backups and restoring](docs/backups.md)
- [Automatic checks](docs/checks.md)
