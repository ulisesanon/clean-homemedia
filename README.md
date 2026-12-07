# Custom Media Server

A self-hosted media server with its own web player, built step by step in
small working pieces ("slices"). Free and open-source tools only, no subscriptions.

👉 **New here? Follow the [installation guide](docs/install.md)** to run it on your Mac.
On the Razer (Windows 11), `install-windows.ps1` sets everything up in one step
([docs/install-razer.md](docs/install-razer.md)).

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
  app ("Add to Home Screen"). On the Razer it can use the NVIDIA graphics card
  for conversions: see [docs/install-razer.md](docs/install-razer.md).

Not built yet: Chromecast, native phone/TV apps, Infuse handoff, chat in
Watch Party, and automatic quality switching while playing (you pick the
quality).

The full build order is in [CLAUDE.md](CLAUDE.md).

## Docs

- [Installation guide](docs/install.md)
- [Installing on the Razer](docs/install-razer.md)
- [Workflow guide](docs/workflow-guide.md)
- [Troubleshooting](docs/troubleshooting.md)
- [Keeping it secure](docs/security.md)
- [Backups and restoring](docs/backups.md)
- [Automatic checks](docs/checks.md)
