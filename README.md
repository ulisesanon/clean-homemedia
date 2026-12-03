# homemedia

A self-hosted music and media server for an old laptop, built to work with the
best existing iPhone apps instead of needing its own.

- **Music:** speaks the [Subsonic / OpenSubsonic API](https://opensubsonic.netlify.app),
  so it works with **Amperfy** (iPhone, with CarPlay and offline downloads),
  play:Sub, Narjo, Symfonium, Feishin and others.
- **Video:** shares your movies and TV shows over WebDAV to **Infuse**, which
  adds posters and plays almost any format. The server checks file names and
  flags the ones Infuse won't recognise. See [docs/VIDEOS.md](docs/VIDEOS.md).

👉 **New here? Follow the [installation guide](docs/INSTALL.md)** to run the server on your Mac.

🔒 **Security:** [docs/SECURITY.md](docs/SECURITY.md): what's protected and the few steps that need you.

📋 **What's being built next:** [docs/PLAN.md](docs/PLAN.md), homemedia's own video app with profiles, requests and more.
   Design spec: [docs/UI.md](docs/UI.md) · Server/app contract: [docs/API.md](docs/API.md)

## Status

**Done:** music server for Amperfy (browse, search, stream, cover art,
playlists, favourites, play counts, lower quality over cellular); video
library and read-only WebDAV share for Infuse with naming checks; installer
with firewall, login limits, automatic updates and nightly backups.

**In progress:** homemedia's own video app, in five stages. See [docs/PLAN.md](docs/PLAN.md).
Stage 1's server side is built: profiles and logins, TMDB details and
artwork, the app's API, direct playback with seeking, and external drive
support in the installer. The status page moved to `/status`.

## How it works

```
homemedia/
  config.py     settings from /etc/homemedia/config.toml
  db.py         SQLite schema
  scanner.py    walks the music folder, reads tags (mutagen), keeps the DB in sync
  subsonic.py   the Subsonic API that phone apps talk to (/rest/*)
  videos.py     scans the videos folder, works out movie / episode from names
  webdav.py     read-only WebDAV share of the videos folder for Infuse (/dav)
  main.py       web server, the app at /, status page at /status, background rescans
  security.py   limits on password guessing, security headers
  backup.py     nightly backup of the database and settings (also to the external drive)
  auth.py       app profiles, hashed passwords and PINs, login sessions
  api.py        the JSON API the web app uses (/api/*, see docs/API.md)
  library.py    builds Home, Library and title pages; kids filtering
  tmdb.py       details, artwork and poster colours from TMDB
  profiles.py   command line: create the admin, reset a password
  drive.py      helpers the installer uses to set up an external drive
  web/          the web app (built separately)
install.sh      one-shot installer for Ubuntu/Debian (service, shared folder, firewall,
                automatic updates, nightly backup, external drive)
setup-usb-backup.sh  optional: encrypted second copy of the backups on a USB stick (restic)
tools/homemedia-restic  the nightly USB backup job it installs
install-arr.sh  optional add-on: Radarr/Sonarr as library managers for media you own
                (no indexers or download clients). See docs/ARR.md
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
# tmdb_api_key = "..."   # optional; never commit a real key
```

Create an app login for yourself:

```bash
HOMEMEDIA_CONFIG=dev.toml .venv/bin/python -m homemedia.profiles create-admin "Me"
```

```bash
HOMEMEDIA_CONFIG=dev.toml .venv/bin/python -m homemedia
```
