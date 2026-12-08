# Installing on Linux

Linux is the most natural home for the server: the containers are Linux,
so nothing sits in between, and an NVIDIA graphics card can be used
directly. **Fedora** gets the most help from the installer (it installs
Docker, the NVIDIA driver and Tailscale for you). On **Ubuntu, Debian and
other Linux systems** you install Docker yourself first (one command), then
the same installer does the rest.

Without a usable graphics card the server converts videos with the
processor; see [No graphics card?](#no-graphics-card) below.

## What you need

- A 64-bit computer (Intel/AMD or ARM) with at least **8 GB of memory** and **20 GB free** for the server.
- **Fedora 44 or 45**, or **Ubuntu 24.04 / Debian 12** or newer. Other
  systems work if they run Docker.
- An account with `sudo` (administrator) rights. Best if it's the first
  account on the computer (user number 1000; check with `id -u`), because
  the containers read your videos and write backups as user 1000.
- Your **GitHub account** (the code is private).
- Your videos in one folder, for example `/srv/media` or a drive under
  `/mnt` or `/media`.

## Fedora: one-step install

Open a terminal and run these one at a time:

```bash
sudo dnf install -y git gh
gh auth login
gh repo clone ulisesanon/clean-homemedia ~/clean-homemedia
cd ~/clean-homemedia
./install.sh
```

For `gh auth login`, choose **GitHub.com**, **HTTPS**, and **Login with a web
browser**.

`install.sh` asks where your videos are, whether phones and TVs at home may
open it, and whether to set up Tailscale. Then it:

1. installs **Docker** from Docker's own repository (it refuses Fedora's
   `moby-engine` package, whose security labels stop the containers reading
   your folders; it tells you how to remove it),
2. with an **NVIDIA card**: installs the NVIDIA driver (RPM Fusion) and the
   NVIDIA Container Toolkit. A new driver needs **one restart**: the script
   says so and stops; restart and run `./install.sh` again. With **Secure
   Boot** on, it first asks you to choose a one-time password; after the
   restart a blue "MOK management" screen appears: choose **Enroll MOK →
   Continue → Yes** and type that password,
3. writes `.env` (random database password, your videos folder, home
   network settings, and the NVIDIA add-on if the card works in containers),
4. makes the `backups` folder,
5. installs and sets up **Tailscale** if you said yes,
6. builds and starts everything (10 to 20 minutes the first time) and
   prints the addresses and the **setup code**.

Open the address, create your account with the setup code, and add the
household under **People**.

**Options:** `./install.sh --help` lists them: `--media /path` (videos
folder), `--lan` / `--no-lan` (home network), `--tailscale` /
`--no-tailscale`, `--cpu` (don't use the graphics card), `--yes` (don't
ask).

Until you log out and back in, Docker commands need `sudo` in front
(`sudo docker compose ps`). To use `docker` without `sudo` from then on:
`sudo usermod -aG docker $USER`, then log out and in.

## Ubuntu, Debian and other Linux

### 1. Install Docker

Docker's convenience script installs Docker and Docker Compose on Ubuntu,
Debian, Raspberry Pi OS and most others:

```bash
curl -fsSL https://get.docker.com | sudo sh
sudo usermod -aG docker $USER
```

Log out and back in (or restart) so `docker` works without `sudo`, then
check: `docker compose version` should print a version. (Prefer to do it
step by step? Docker's guide for your system is at
<https://docs.docker.com/engine/install/>. Don't use the `docker.io` or
`podman-docker` packages: they often lack `docker compose`.)

### 2. Get the code and install

```bash
sudo apt install -y git gh
gh auth login
gh repo clone ulisesanon/clean-homemedia ~/clean-homemedia
cd ~/clean-homemedia
./install.sh
```

(If `apt` can't find `gh`, install it as described at
<https://github.com/cli/cli#installation>.)

`install.sh` does steps 3 to 6 from the Fedora list above. It doesn't
install drivers or Tailscale on these systems: for the graphics card see
the next section, and for Tailscale see [Away from home](#away-from-home).

### 3. NVIDIA card on Ubuntu/Debian (optional)

1. **Driver:** on Ubuntu, `sudo ubuntu-drivers install`, then restart. On
   Debian, follow <https://wiki.debian.org/NvidiaGraphicsDrivers>. Check
   with `nvidia-smi`: it should name the card.
2. **NVIDIA Container Toolkit:** follow NVIDIA's instructions for your
   system at
   <https://docs.nvidia.com/datacenter/cloud-native/container-toolkit/latest/install-guide.html>
   (the "apt" section), then:

   ```bash
   sudo nvidia-ctk runtime configure --runtime=docker
   sudo systemctl restart docker
   ```

3. Check containers can see the card:

   ```bash
   docker run --rm --gpus all -e NVIDIA_DRIVER_CAPABILITIES=compute,video,utility fedora:45 nvidia-smi -L
   ```

4. Run `./install.sh` again. It notices the card works and switches
   conversions to it ("Video conversion: nvenc" at the end).

## No graphics card?

Without an NVIDIA card, or with **Intel or AMD graphics**, conversions use
the processor. Everything still works:

- MP4 files with H.264 video play as they are, and many other files are only
  **repackaged**, which takes seconds even for a whole film.
- Real conversions (HEVC/H.265 or 10-bit files, 4K, choosing 720p or 480p,
  another audio language) keep the processor busy. A modern 4-core or
  better processor usually keeps up with one or two at a time; a small
  low-power computer or an old laptop may not, so lean on Direct play there.

**Intel and AMD graphics (VAAPI):** the server has a setting for them
(`TRANSCODE_HW_ACCEL=vaapi`), but it isn't ready to use yet: the backend
image doesn't include the Intel/AMD video drivers, and it has never been
tried on real hardware. Leave it on the processor for now.

[no-gpu.md](no-gpu.md) has the ways to keep a processor-only server smooth.

## Away from home

**Fedora:** say yes to Tailscale in `install.sh` (or run
`./install.sh --tailscale` later). It installs Tailscale, signs you in, and
serves the site on `https://<name>.<tailnet>.ts.net`.

**Other Linux:** install Tailscale with its one-line installer, sign in,
and follow [security.md](security.md) step 2:

```bash
curl -fsSL https://tailscale.com/install.sh | sh
sudo tailscale up
sudo tailscale serve --bg 3000
sudo tailscale serve --bg --https=8000 8000
```

Then add the `ts.net` name to `PUBLIC_HOSTNAMES` in `.env` (and
`COOKIE_SECURE=true` if you don't open the server to the home network), and
run `docker compose up -d`.

Either way, first turn on **MagicDNS** and **Enable HTTPS** at
<https://login.tailscale.com/admin/dns>. If you reach the server with `ssh`,
also do step 4 of [security.md](security.md) (sign in with a key).

## Requests with Radarr and Sonarr (optional)

Run Radarr and Sonarr in Docker on the same computer, with their root
folders inside your videos folder. Add their addresses and API keys to
`.env`:

```
RADARR_URL=http://host.docker.internal:7878
RADARR_API_KEY=paste-radarr-key
SONARR_URL=http://host.docker.internal:8989
SONARR_API_KEY=paste-sonarr-key
```

and run `docker compose up -d`. New files on a Linux disk appear within
seconds by themselves. For the "On Import" webhook (useful for network
drives), the password is already in `.env` (`grep LIBRARY_WEBHOOK_TOKEN .env`; if you wrote `.env` by hand, add
`LIBRARY_WEBHOOK_TOKEN=` with a long random password and run
`docker compose up -d`);
set it up as in [install-windows.md](install-windows.md#requests-with-radarr-and-sonarr-optional).
On Linux, Radarr's and Sonarr's own containers need
`--add-host=host.docker.internal:host-gateway` (or `extra_hosts` in their
Compose file) to reach that webhook address. That only works when the
server answers the home network (`BIND_ADDRESS=0.0.0.0`, the installer's
"yes" to home Wi-Fi). If it answers only this computer (`--no-lan`), Radarr
and Sonarr in containers can't reach it: skip the webhook (new files still
appear by themselves), or, for Radarr and Sonarr installed directly on this
computer (not in Docker), use `http://localhost:8000/api/hooks/library`.

## Backups

The database is backed up every night at 3:30 into `~/clean-homemedia/backups`,
newest 14 kept. Add a **second copy on another drive**:

```bash
mkdir -p /mnt/backup/media-server-backups
touch /mnt/backup/media-server-backups/.media-server-backups
sudo chown -R 1000:1000 /mnt/backup/media-server-backups   # skip on FAT/exFAT drives
echo 'BACKUP_COPY_HOST_PATH=/mnt/backup/media-server-backups' >> .env
docker compose up -d
docker compose run --rm backup once
```

The last command should end with `second copy saved`. Details and restoring:
[backups.md](backups.md).

## Updating

```bash
cd ~/clean-homemedia
docker compose run --rm backup once
git pull
./install.sh --yes
```

`--yes` keeps your earlier answers. Your settings, accounts and progress
stay.

## Troubleshooting on Linux

| Problem | What to do |
|---|---|
| `permission denied ... docker.sock` | Use `sudo docker …`, or add yourself to the `docker` group (above) and log in again |
| Videos folder looks empty to the server | The containers read as user 1000. Make the videos readable: `sudo chmod -R a+rX /path/to/videos` |
| "Fedora's own Docker (moby-engine) is installed" | `sudo dnf remove moby-engine`, then `./install.sh` again (your images are kept) |
| `nvidia-smi` fails after the restart (Fedora) | Usually Secure Boot: the key wasn't enrolled. `sudo mokutil --import /etc/pki/akmods/certs/public_key.der`, restart, choose **Enroll MOK** on the blue screen |
| "Video conversion: none" with an NVIDIA card | Check the two `nvidia-smi` commands above work, then `./install.sh` again |
| Too many folders to watch (very big library) | Add `LIBRARY_WATCH=false` to `.env` and run `docker compose up -d`; the library then re-checks on a timer only |
| Backups fail with "permission denied" | `sudo chown 1000:1000 backups` |

More in [troubleshooting.md](troubleshooting.md).

## By hand (without install.sh)

1. Install Docker (above) and get the code.
2. Create `.env`:

   ```
   POSTGRES_PASSWORD=pick-a-long-password
   MEDIA_HOST_PATH=/srv/media
   FRONTEND_MODE=production
   TZ=America/Los_Angeles
   # Only with a working NVIDIA card and container toolkit:
   COMPOSE_FILE=docker-compose.yml:docker-compose.nvidia.yml
   # Phones and TVs at home (this computer's address on your network):
   BIND_ADDRESS=0.0.0.0
   PUBLIC_HOSTNAMES=192.168.1.50
   ```

3. Start it:

   ```bash
   mkdir -p backups && sudo chown 1000:1000 backups
   docker compose up -d --build
   docker compose logs backend | grep "setup code"
   ```

Docker opens ports 3000 and 8000 to the home network itself when
`BIND_ADDRESS=0.0.0.0`; there's normally no firewall rule to add.
