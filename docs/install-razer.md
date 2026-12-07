# Installing on the Razer (Windows 11)

This sets the media server up on the Razer laptop so it can serve the whole
house: your library, live TV, requests, and watching on phones, tablets and
TVs, using the NVIDIA graphics card for video conversion. The server's
containers are Linux (the backend is built on Fedora 45); on Windows they run
in **Docker Desktop**, through WSL 2. (OrbStack is the Mac equivalent and
doesn't run on Windows.)

## Why Docker and not a virtual machine?

Docker Desktop on Windows runs Linux containers through WSL 2, and it can
hand the NVIDIA graphics card to the containers. That's what makes video
conversion fast. Ordinary virtual machines on Windows (Hyper-V, VirtualBox)
can't share the graphics card, so conversion would be slow and the
processor would be busy. Docker is also what the rest of this project
already uses, so nothing changes in how it's run.

## One-step install

1. **Download the installer.** Signed in to GitHub in your browser, open
   <https://github.com/ulisesanon/clean-homemedia/blob/main/install-windows.ps1>,
   click the **download** button (an arrow, top right of the file), and keep it
   in Downloads.
2. **Run it:** right-click `install-windows.ps1` → **Run with PowerShell**,
   and say **Yes** when Windows asks for administrator rights. (If Windows
   refuses to run scripts, open PowerShell and run
   `powershell -ExecutionPolicy Bypass -File $HOME\Downloads\install-windows.ps1`.)

It shows each step as it goes and asks a few questions:

- **Tailscale** for watching away from home (yes if you use it),
- **Home Wi-Fi**: may phones, tablets and TVs at home open it (normally yes;
  it adds a Windows Firewall rule for ports 3000 and 8000 on private networks),
- **Keep the Razer awake** while plugged in (yes for a server),
- **Your videos folder**, in a folder picker (for example `D:\Media`).

Then it:

1. checks the NVIDIA card (containers use the normal Windows driver; keep it
   updated with the NVIDIA app),
2. installs **WSL 2** and **Ubuntu** if they're missing. The first time,
   Windows needs a **restart**: run the installer again afterwards. Ubuntu asks
   you to choose a Linux user name and password (only for Linux; `sudo` asks
   for that password later). When you see a Linux prompt, type `exit`,
3. installs and starts **Docker Desktop** (accept its terms the first time),
4. installs **Tailscale** if you said yes,
5. inside Ubuntu: installs Git, signs you in to **GitHub** in the browser (the
   code is private), downloads the code to `~/clean-homemedia`, and runs
   `install.sh`. That checks the graphics card works in containers, writes
   `.env` with a generated database password and your settings, makes the
   backups folder, serves the site on your Tailscale address over HTTPS (as in
   [security.md](security.md) step 2), and builds and starts everything.

The first build takes 10 to 20 minutes. At the end you see something like:

```
==> Done. The media server is running.
    On this computer:   http://localhost:3000
    At home:            http://192.168.1.50:3000
    Away from home:     https://razer.tail1234.ts.net
    Video conversion:   nvenc

    Setup code for the first (administrator) account: K7QX2MPA
```

Open the address, create your account with the setup code, then carry on
with "Watch from other devices" and "Requests with Radarr and Sonarr" below.

**Good to know:**

- **Run it again any time** to update the server (it pulls the newest code and
  restarts), change the videos folder, or add Tailscale. It never changes the
  database password once it exists and never deletes anything; before
  changing `.env` it keeps the old one as `.env.before-install`.
- **Docker Desktop must be running.** In Docker Desktop, Settings → General →
  turn on **Start Docker Desktop when you sign in to your computer**. The
  containers start again by themselves after a restart.
- **Windows drives** (`D:\…`) don't tell Linux about new files, so the
  installer sets the library to re-check every 2 minutes; the Sonarr/Radarr
  webhook (step 6) makes it instant.
- **"Video conversion: none"** means containers couldn't use the card.
  Everything else works; see "Graphics Card (NVIDIA) on the Razer" in
  [troubleshooting.md](troubleshooting.md).
- **Keep a copy of `.env`** (in Ubuntu: `~/clean-homemedia/.env`; in File
  Explorer: `\\wsl$\Ubuntu\home\<you>\clean-homemedia`) in your password
  manager: a backup can't be restored without its database password.
- **Your network must be "Private"** in Windows (Settings → Network &
  internet → your Wi-Fi or Ethernet → Network profile type), or other devices
  can't connect. The installer warns if it isn't.

The steps below do the same by hand, if you'd rather (or if the installer
stops somewhere and you want to see what it does).

## By hand, 1. Install the tools (once)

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

## By hand, 2. Get the code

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

## By hand, 3. Settings (.env)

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

## By hand, 4. Start it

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
   and `SONARR_URL=http://host.docker.internal:8989`. (On plain Linux Docker, e.g. Fedora, Radarr's and
   Sonarr's own containers need `--add-host=host.docker.internal:host-gateway`,
   or `extra_hosts` in their Compose file, to reach the webhook below.)
3. Restart: `docker compose -f docker-compose.yml -f docker-compose.nvidia.yml up -d` (installed with the installer: `docker compose up -d`).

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

- **Installed with the installer:** `docker compose down` stops it and `docker compose up -d` starts it (in Ubuntu, in `~/clean-homemedia`); running `install-windows.ps1` again updates it. The two lines below are for a manual install.
- **Stop:** `docker compose down`. **Start again:** the command from step 4.
- **Update:** `git pull`, then the command from step 4 with `--force-recreate` added at the end (so the web page restarts and picks up new parts).
- **Keep it awake:** in Windows power settings, set "When plugged in, put my
  device to sleep" to **Never**, or the server goes away when the Razer sleeps.
- **Check the graphics card is used:** after converting something, the status
  pill at the top of the page says "HW accel: nvenc". If it says "none", the
  backend log explains why: `docker compose logs backend | grep -i hardware`.

If something doesn't work, see [troubleshooting.md](troubleshooting.md).

## Fedora instead of Windows

If the Razer (or another computer) ever runs **Fedora Linux directly**,
`install.sh` also installs everything there itself: Docker from Docker's
repository, the NVIDIA driver (RPM Fusion) and the NVIDIA Container Toolkit,
and Tailscale. Clone the code (`sudo dnf install -y git gh`, `gh auth login`,
`gh repo clone ulisesanon/clean-homemedia`), then in that folder run
`./install.sh`. The first NVIDIA driver install asks for one restart (and,
with Secure Boot on, to enroll a key on the blue "MOK management" screen:
**Enroll MOK → Continue → Yes**); run `./install.sh` again afterwards.
Update with `git pull && ./install.sh --yes`. It also runs on a Mac with
OrbStack, without the graphics card. Options: `./install.sh --help`.
