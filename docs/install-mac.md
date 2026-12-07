# Installing on a Mac

This gets the media server running on a Mac: for trying it out, for
working on it, or as the household's server if the Mac stays on. You don't
need to know how to code. Every command is copy and paste.

**Time:** about 20 minutes, most of it waiting for downloads.

**About the graphics chip:** the server's containers run in a small Linux
system inside the Mac, and Docker on a Mac **can't reach the Mac's graphics
chip** (Apple's video encoder isn't available to Linux). So video
conversion always uses the processor here, and the server says
"Video conversion: none". That's expected. Apple-silicon processors are
fast, so this works well for a household; [What to expect without a graphics
card](#what-to-expect-without-a-graphics-card) below explains what's quick
and what isn't.

## What you need

- A Mac with **Apple silicon** (M1 or newer) is best. An Intel Mac works
  too, but converts more slowly.
- A recent **macOS** (13 Ventura or newer), at least **8 GB of memory**, and about
  **20 GB of free disk space**.
- Your **GitHub account** (the code is private).
- Your videos in one folder, on the Mac or on a drive plugged into it
  (for example `/Volumes/Media`).

## Step 1: Install OrbStack

OrbStack runs the server's containers on your Mac. It's free for personal
use and also installs the `docker` command. (Docker Desktop for Mac works
too, if you already have it; OrbStack is lighter and faster.)

1. Download it from <https://orbstack.dev/download> and open the `.dmg`.
2. Drag **OrbStack** into **Applications**, then open it.
3. When it asks, choose **Docker** and let it finish setting up.
4. In OrbStack's settings, turn on **Start at login**, so the server comes
   back after a restart.
5. Check it works. Open **Terminal** (press ⌘ Space, type *Terminal*, press
   Return) and run:

   ```bash
   docker compose version
   ```

   You should see a line like `Docker Compose version v2.x.x`.

OrbStack must be running (its icon in the menu bar) whenever you use the
server.

## Step 2: Get the code

1. Download **GitHub Desktop** from <https://desktop.github.com> and sign in
   with your GitHub account.
2. Choose **File → Clone Repository**, pick **clean-homemedia**, and click
   **Clone**. It goes into `Documents/GitHub/clean-homemedia` unless you
   choose another folder.
3. In Terminal, go into that folder:

   ```bash
   cd ~/Documents/GitHub/clean-homemedia
   ```

   Every command from here on is run from this folder.

## Step 3: Run the installer

```bash
./install.sh
```

It asks:

- **Where your videos are**: type the folder's full path, for example
  `/Volumes/Media` (spaces are fine as they are: `/Volumes/My Media`).
  Dragging the folder from Finder into Terminal adds `\` before spaces,
  which the installer doesn't accept; remove them, or start it as
  `./install.sh --media "/Volumes/My Media"`. To just try it out, use
  the `test-media` folder in the project (put a short `.mp4` or `.mkv` in it
  first; `test-media/README.md` has a command that makes a 2-second test
  clip).
- **Whether phones, tablets and TVs at home may open it** (yes if this Mac
  is the household's server; no if it's only for you). If macOS then asks
  whether OrbStack may accept incoming connections, click **Allow**.
- **Tailscale**: on a Mac the installer doesn't set it up itself; see
  [Away from home](#away-from-home) below.

Then it writes the settings file `.env` (with a random database password),
makes the `backups` folder, and builds and starts everything. **The first
time takes 10 to 20 minutes**: it downloads Fedora Linux, FFmpeg,
PostgreSQL and the web page's parts. At the end it prints:

```
==> Done. The media server is running.
    On this computer:   http://localhost:3000
    At home:            http://192.168.1.20:3000
    Video conversion:   none

    Setup code for the first (administrator) account: K7QX2MPA
```

## Step 4: Check it works

1. Open <http://localhost:3000>. The first time, it asks you to **create the
   first account**: that's you, the administrator. Type the **setup code**
   the installer printed. (Lost it? `docker compose logs backend | grep "setup code"`;
   a new code is made each time the backend restarts.)
2. Later, add the rest of the household under **People**.
3. Your videos appear by themselves; there's no Scan button. The server
   notices new files within seconds (and checks the whole folder again
   every 10 minutes). Open the **Movies** tab (the film-strip icon at the
   top): your videos are there. With an empty folder the page says there
   are no videos yet and shows sample posters, which are only pictures.
4. Open a video and press **Play**. The player picks the mode by itself:
   **Direct stream** (the original file) when your browser can play it,
   otherwise **HLS (converted)**. HLS starts within a few seconds and
   converts the rest while you watch; after that it's kept for next time.
5. Pause, reload the page, and play again: it picks up where you stopped.

If something doesn't work, see [troubleshooting.md](troubleshooting.md).

## What to expect without a graphics card

- **Most videos cost almost nothing.** MP4 files with H.264 video play as
  they are. Many others (H.264 in MKV, for example) are only
  **repackaged**, which takes seconds even for a whole film.
- **Real conversions use the processor**: HEVC/H.265 or 10-bit files, 4K,
  choosing 720p or 480p, or another audio language. An M-series Mac
  usually keeps up with one or two at a time, and the fans may spin up.
- **Safari plays more files directly** than Chrome or Firefox (HEVC in MP4,
  for example), so on Apple devices fewer videos need converting at all.

[no-gpu.md](no-gpu.md) has the ways to keep it smooth: files that play
directly, converting your library ahead of time, lower qualities, and a
bigger cache for converted copies.

## Using the Mac as the household's server

- **Keep it awake.** System Settings → **Energy** (or **Battery → Options**
  on a laptop) → turn on **Prevent automatic sleeping when the display is
  off** (for laptops, when on power adapter). A sleeping Mac is a missing
  server. A MacBook with its lid closed sleeps unless it's connected to a
  display.
- **External drives:** keep the videos drive plugged in. If it's unplugged,
  the server keeps the catalog and everyone's progress (it never wipes them
  because a drive went missing); plug it back in and restart with
  `docker compose up -d`.
- **Give the Mac a fixed address** in your router, so the "At home" address
  doesn't change.
- **Privacy prompts:** if macOS asks whether OrbStack may access a folder or
  a removable volume, click **Allow**, or the server sees an empty folder.

## Away from home

1. Install **Tailscale** from <https://tailscale.com/download/mac> and sign
   in. (The download from Tailscale's site, rather than the App Store, comes
   with the `tailscale` command used below.)
2. At <https://login.tailscale.com/admin/dns> turn on **MagicDNS** and
   **Enable HTTPS**.
3. In Terminal, serve the site over HTTPS:

   ```bash
   tailscale serve --bg 3000
   tailscale serve --bg --https=8000 8000
   ```

   If `tailscale` isn't found, use
   `/Applications/Tailscale.app/Contents/MacOS/Tailscale` instead. The first
   command prints your address, like `https://macbook.tail1234.ts.net`.
4. Add that name (without `https://`) to `PUBLIC_HOSTNAMES` in `.env`
   (comma-separated if there's already a home address there). If phones at
   home don't use the plain-http address, also set `COOKIE_SECURE=true`.
   Open `.env` with `open -e .env`.
5. Apply it: `docker compose up -d`.

On your phone, with Tailscale on, open that address. More (inviting family,
limiting what they reach) in [security.md](security.md).

## Backups

The database is backed up every night at 3:30 into the `backups` folder
next to `docker-compose.yml`, newest 14 kept. If the Mac is asleep then,
the backup runs when it wakes. Add a second copy on an external drive:

```bash
mkdir -p /Volumes/Backup/media-server-backups
touch /Volumes/Backup/media-server-backups/.media-server-backups
echo 'BACKUP_COPY_HOST_PATH=/Volumes/Backup/media-server-backups' >> .env
docker compose up -d
docker compose run --rm backup once
```

The last command should end with `second copy saved`. Details and restoring:
[backups.md](backups.md).

## Everyday use

| What | How |
|---|---|
| Stop | `docker compose down` |
| Start | `docker compose up -d` (OrbStack must be running) |
| Update | In GitHub Desktop: **Fetch origin**, then **Pull origin**. Then `./install.sh --yes` |
| Use another videos folder | `./install.sh --media /Volumes/Media` |
| Live TV (optional) | Add a channel playlist on the Live TV page; see [livetv/README.md](../livetv/README.md) |

⚠️ **`docker compose down -v` erases the database** (accounts, progress,
catalog). Never add `-v` unless you want to start over from empty.

**Ports used:** 3000 (web page), 8000 (backend) and 5432 (database, only
reachable from this Mac). If another program already uses one, see
[troubleshooting.md](troubleshooting.md).

## By hand (without install.sh)

After steps 1 and 2:

```bash
mkdir -p backups
docker compose up -d --build
```

This uses the `test-media` folder and a built-in database password, fine
while the server only answers this Mac. To choose your own, create `.env`
(`open -e .env` after `touch .env`) **before the first start**:

```
POSTGRES_PASSWORD=pick-a-long-password
MEDIA_HOST_PATH=/Volumes/Media
```

To change the password later, keep the database and change it in two
places: first inside the database (it asks for the new password twice):

```bash
docker compose exec db psql -U mediauser -d mediaserver -c "\\password mediauser"
```

then put the same password in `.env` as `POSTGRES_PASSWORD` and run
`docker compose up -d`.
