# Installing the media server

The media server runs as four small Linux "containers" (the database, the
backend that reads and converts videos, the web page, and the nightly
backup). Docker runs them, so the same server works on a Mac, a Windows PC
or a Linux computer. You don't need to know how to code: every step is
copy and paste, and on every system there's an installer that does most of
it for you.

## Pick your computer

| Your server computer | Guide | One-step installer | Graphics card for video conversion |
|---|---|---|---|
| **Windows 11** (for example the Razer) | [install-windows.md](install-windows.md) | `install-windows.ps1` | NVIDIA: yes. Intel/AMD: no, uses the processor |
| **Linux** (Fedora, Ubuntu, Debian…) | [install-linux.md](install-linux.md) | `./install.sh` | NVIDIA: yes. Intel/AMD: not yet, uses the processor |
| **Mac** (Apple silicon or Intel) | [install-mac.md](install-mac.md) | `./install.sh` | Never: Docker on a Mac can't reach the graphics chip |

**Which is best for a server that's always on?** A computer with an NVIDIA
graphics card (the Razer) is fastest, because the card converts videos
while the processor stays free. Any of the three works, though: without a
usable graphics card the server converts with the processor instead, and
[no-gpu.md](no-gpu.md) explains how to keep that smooth.

## What every computer needs

- **A 64-bit computer**, ideally with **8 GB of memory** or more and **20 GB of free disk space** for the server itself, plus
  room for converted copies (up to 50 GB by default, see
  [no-gpu.md](no-gpu.md#4-keep-converted-copies-longer)).
- **An internet connection** for the install (it downloads Fedora Linux,
  FFmpeg, PostgreSQL and the web page's parts, a few gigabytes in all).
- **Your GitHub account**: the code is private, so the installer asks you to
  sign in to GitHub once.
- **Your videos** in one folder (subfolders are fine), on this computer or a
  drive plugged into it. The server only ever reads them; it never changes
  or deletes a video.
- Optional: a free **TMDB** key for posters and details, **Tailscale** for
  watching away from home, and **Radarr/Sonarr** for requesting downloads.

## What happens during the install (all systems)

1. Docker is installed or checked.
2. The graphics card is checked: if containers can use an NVIDIA card,
   conversions use it; otherwise they use the processor.
3. A settings file called `.env` is written next to `docker-compose.yml`,
   with a random database password, your videos folder, and whether phones
   and TVs at home may open the server.
4. A `backups` folder is made for the nightly database backup.
5. Optionally, Tailscale is set up so you can watch away from home over
   HTTPS.
6. Everything is built and started (10 to 20 minutes the first time), and
   it prints the address and a **setup code** for the first account.

Then open the address, create the first account (you, the administrator)
with the setup code, and add the rest of the household under **People**.

**Keep a copy of `.env`** in your password manager: a backup can't be
restored without its database password.

## After installing

| What | Where |
|---|---|
| Watch away from home (Tailscale, HTTPS) | [security.md](security.md), step 2 (the installer can do it for you) |
| No graphics card, or a slow processor | [no-gpu.md](no-gpu.md) |
| Nightly backups, second copy, restoring | [backups.md](backups.md) |
| Live TV playlist and guide | [livetv/README.md](../livetv/README.md) |
| Something doesn't work | [troubleshooting.md](troubleshooting.md) |

## Everyday commands (all systems)

Run these in the `clean-homemedia` folder (on Windows: in the **Ubuntu**
window, in `~/clean-homemedia`). The installer writes which files to use
into `.env`, so the plain commands below are all you need.

| What | Command |
|---|---|
| Is it running? | `docker compose ps` |
| Stop it | `docker compose down` |
| Start it | `docker compose up -d` |
| See what the backend says | `docker compose logs backend --tail 50` |
| Find the setup code again | `docker compose logs backend \| grep "setup code"` |
| Make a backup now | `docker compose run --rm backup once` |
| Update to the newest version | Windows: run `install-windows.ps1` again. Mac and Linux: `git pull && ./install.sh --yes` |

**Updating a server installed before December 2026?** The database moved
to PostgreSQL 19, which needs a one-time step for an existing database: see
["Database won't start"](troubleshooting.md#database-wont-start-unused-mountvolume-postgresql-19).

⚠️ **Never add `-v` to `docker compose down`.** `docker compose down -v`
erases the database: every account, all watch progress and the catalog.

The server starts again by itself after the computer restarts, as long as
Docker starts (on Windows and the Mac, Docker Desktop or OrbStack must be
set to open when you sign in).
