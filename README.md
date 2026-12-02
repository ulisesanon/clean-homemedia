# homemedia

A self-hosted music and media server for an old laptop, built to work with the
best existing iPhone apps instead of needing its own.

- **Music:** speaks the [Subsonic / OpenSubsonic API](https://opensubsonic.netlify.app),
  so it works with **Amperfy** (iPhone, with CarPlay and offline downloads),
  play:Sub, Narjo, Symfonium, Feishin and others.
- **Video:** shares your movies and TV shows over WebDAV to **Infuse**, which
  adds posters and plays almost any format. The server checks file names and
  flags the ones Infuse won't recognise. See [docs/VIDEOS.md](docs/VIDEOS.md).

👉 **New here? Follow the [beginner setup guide](docs/SETUP.md).**

🔒 **Security:** [docs/SECURITY.md](docs/SECURITY.md): what's protected and the few steps that need you.

📋 **What's being built next:** [docs/PLAN.md](docs/PLAN.md), homemedia's own video app with profiles, requests and more.

## Status

| Stage | What | Status |
|---|---|---|
| 1 | Music library: scan folders, read tags and cover art, SQLite | ✅ |
| 2 | Subsonic API: browse, search, stream, cover art, playlists, favorites, play counts, transcoding over cellular | ✅ |
| 3 | Video library: movies and shows detected from names, read-only WebDAV share for Infuse, naming checks | ✅ |
| 4 | Web app: browse and manage the library, upload from a browser | ⏳ |
| 5 | Extras: lyrics, multiple users, synced "continue where I left off" | ⏳ |

## How it works

```
homemedia/
  config.py     settings from /etc/homemedia/config.toml
  db.py         SQLite schema
  scanner.py    walks the music folder, reads tags (mutagen), keeps the DB in sync
  subsonic.py   the Subsonic API that phone apps talk to (/rest/*)
  videos.py     scans the videos folder, works out movie / episode from names
  webdav.py     read-only WebDAV share of the videos folder for Infuse (/dav)
  main.py       web server, status page, background rescans
install.sh      one-shot installer for Ubuntu/Debian (systemd service, Samba share)
install-macos.sh  backup option: installer for a Mac (background service, keeps the Mac awake).
                  Syntax-checked but not yet run on a real Mac
```

- Albums are grouped by album name within a folder. Compilations with a
  different artist on every track and no "album artist" tag become one
  "Various Artists" album, and CD1/CD2 subfolders join into one album.
- IDs are derived from file paths and tag names, so they **stay the same across
  rescans**. Phone apps rely on this for offline downloads and playlists.
- Streaming serves the original file, with seeking support. When an app asks for
  a lower bitrate (for example on cellular), ffmpeg converts it on the fly.

## Development

```bash
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest            # needs ffmpeg installed
```

Run locally with a config file:

```toml
# dev.toml
music_dir = "~/Music"
data_dir = "./data"
username = "me"
password = "pw"
```

```bash
HOMEMEDIA_CONFIG=dev.toml .venv/bin/python -m homemedia
```
