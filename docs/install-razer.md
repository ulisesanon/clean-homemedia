# Installing on the Razer (Windows, Docker, NVIDIA)

This sets the media server up on the Razer laptop so it can serve the whole
house: your library, live TV, requests, and watching on phones, tablets and
TVs. It runs in **Docker Desktop**, using the graphics card for video
conversion.

## Why Docker and not a virtual machine?

Docker Desktop on Windows runs Linux containers through WSL 2, and it can
hand the NVIDIA graphics card to the containers. That's what makes video
conversion fast. Ordinary virtual machines on Windows (Hyper-V, VirtualBox)
can't share the graphics card, so conversion would be slow and the
processor would be busy. Docker is also what the rest of this project
already uses, so nothing changes in how it's run.

## 1. Install the tools (once)

1. **NVIDIA driver:** install the latest "Game Ready" or "Studio" driver
   from nvidia.com (GeForce Experience / NVIDIA app can do it). It includes
   what WSL 2 needs for the graphics card.
2. **WSL 2:** open PowerShell as administrator and run:

   ```powershell
   wsl --install
   ```

   Restart when asked. This installs Ubuntu.
3. **Docker Desktop:** install it from docker.com. In **Settings → General**,
   make sure **Use the WSL 2 based engine** is on. In **Settings → Resources →
   WSL integration**, turn it on for Ubuntu.
4. **Git:** in the Ubuntu window: `sudo apt install -y git`.

Check the graphics card is visible to Docker:

```bash
docker run --rm --gpus all nvidia/cuda:12.6.3-base-ubuntu24.04 nvidia-smi
```

It should print a table naming your NVIDIA card.

## 2. Get the code

In the **Ubuntu** window (not PowerShell), so files live on the fast Linux
disk. The repository is private, so sign in to GitHub first (install the
GitHub CLI with `sudo apt install -y gh`, then run `gh auth login` and
follow the prompts):

```bash
gh repo clone ulisesanon/clean-homemedia
```

```bash
cd clean-homemedia
```

## 3. Settings (.env)

Create a file named `.env` in that folder (`nano .env`) with:

```
# Choose your own database password before the first start.
POSTGRES_PASSWORD=pick-a-long-password

# Where your videos are. A Windows drive appears under /mnt, e.g. D:\Media:
MEDIA_HOST_PATH=/mnt/d/Media

# Faster frontend for everyday use.
FRONTEND_MODE=production

# Watch from other devices at home: the Razer's address(es).
BIND_ADDRESS=0.0.0.0
PUBLIC_HOSTNAMES=192.168.1.50,razer

# Optional: posters, details and searching for new titles (free key from themoviedb.org).
TMDB_API_KEY=

# Optional: "Request title" downloads (see step 6).
RADARR_URL=
RADARR_API_KEY=
SONARR_URL=
SONARR_API_KEY=
```

Replace `192.168.1.50` with the Razer's address on your network (in
PowerShell, `ipconfig`, the "IPv4 Address" of your Wi-Fi or Ethernet
adapter). Giving the Razer a fixed address in your router is a good idea.

**About Windows drives (`/mnt/d/...`):** Windows doesn't tell Linux when files
change there, so new videos are picked up by the regular re-check instead of
instantly: within 10 minutes by default. For quicker pickup add
`LIBRARY_RESCAN_SECONDS=120`. Files kept on the Linux disk (e.g. in
`~/media`) are noticed within seconds.

## 4. Start it

```bash
docker compose -f docker-compose.yml -f docker-compose.nvidia.yml up -d --build
```

The first start takes a while (it downloads and builds everything). Then:

1. On the Razer, open <http://localhost:3000>.
2. **Create the first account.** It becomes the administrator. The page asks
   for a **setup code**: it's printed in the server's log, so only you (with
   access to the Razer) can create this account. In PowerShell, in the
   project folder, run:

   ```powershell
   docker compose logs backend | Select-String "setup code"
   ```

   Type the 8-letter code into the page. A new code is made each time the
   backend restarts; once the first account exists, no code is needed.
3. Under **People**, add everyone else, including kids' profiles (they only
   see titles rated for their age; titles without a rating are hidden from
   them, so set up TMDB for kids' profiles to show anything).

## 5. Watch from other devices

- **Windows Firewall:** the first time, Windows may ask whether Docker can
  accept connections. Allow it on **Private networks**. If devices can't
  connect, allow ports 3000 and 8000 for private networks in "Windows
  Defender Firewall → Advanced settings → Inbound rules".
- On a phone, tablet or laptop at home, open `http://192.168.1.50:3000`
  (your Razer's address).
- **As an app:** on iPhone/iPad, Safari → Share → **Add to Home Screen**; on
  Android, Chrome → **Install app**. It opens full-screen like an app.
- **AirPlay:** in Safari on a Mac, iPhone or iPad, the player's AirPlay button
  sends the video to an Apple TV.
- **Away from home:** install **Tailscale** (free) on the Razer and on your
  phone, sign in to both, and open `http://razer:3000` (the Razer's Tailscale
  name; add that name to `PUBLIC_HOSTNAMES`). Nothing is opened to the
  internet. On slow connections, choose a lower **Quality** in the player.

## 6. Requests with Radarr and Sonarr (optional)

"Request title" in the search bar hands movies to **Radarr** and shows to
**Sonarr**, which download them. Run them in Docker too (see their
documentation; linuxserver.io images are common), then:

1. In each app, set the **root folder** to the same media folder the server
   reads (the folder behind `MEDIA_HOST_PATH`), e.g. movies in
   `D:\Media\Movies` and shows in `D:\Media\Shows`.
2. Copy each app's **API key** (Settings → General) into `.env`. For apps
   running in Docker on the same Razer, use `RADARR_URL=http://host.docker.internal:7878`
   and `SONARR_URL=http://host.docker.internal:8989`.
3. Restart: `docker compose -f docker-compose.yml -f docker-compose.nvidia.yml up -d`.

When a download finishes, the file appears in the library by itself and
the request is marked "available".

**Instant pickup (recommended on Windows drives):** add a line
`LIBRARY_WEBHOOK_TOKEN=` followed by a long random password to `.env`. Then in
Sonarr and Radarr: Settings → Connect → + → **Webhook**, URL
`http://host.docker.internal:8000/api/hooks/library`, method POST, trigger
**On Import** (and On Upgrade), and put the same password in the **Password**
field (any username). The library then checks the moment a download lands,
instead of at the next timed check.

## 7. Everyday use

- **Stop:** `docker compose down`. **Start again:** the command from step 4.
- **Update:** `git pull`, then the command from step 4 with `--force-recreate` added at the end (so the web page restarts and picks up new parts).
- **Keep it awake:** in Windows power settings, set "When plugged in, put my
  device to sleep" to **Never**, or the server goes away when the Razer sleeps.
- **Check the graphics card is used:** after converting something, the status
  pill at the top of the page says "HW accel: nvenc". If it says "none", the
  backend log explains why: `docker compose logs backend | grep -i hardware`.

If something doesn't work, see [troubleshooting.md](troubleshooting.md).
