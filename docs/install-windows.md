# Installing on Windows 11 (for example the Razer)

This sets the media server up on a Windows 11 PC so it can serve the whole
house: your library, Live TV, requests, and watching on phones, tablets and
TVs. With an NVIDIA graphics card (like the Razer's) it uses the card to
convert videos; without one it uses the processor (see
[No NVIDIA card?](#no-nvidia-card) below).

The server's containers are Linux. On Windows they run in **Docker
Desktop**, which uses **WSL 2** (Microsoft's built-in Linux, here Ubuntu).
You'll see a few commands typed into an "Ubuntu" window: that's Linux
running inside Windows.

**Why Docker and not a virtual machine?** Docker Desktop can hand the
NVIDIA graphics card to the containers, which is what makes conversion
fast. Ordinary virtual machines on Windows (Hyper-V, VirtualBox) can't
share the card.

## What you need

- **Windows 11** (Home or Pro), 64-bit, with **virtualization turned on**
  in the BIOS/UEFI (it usually is; if WSL refuses to install, this is why).
- At least **8 GB of memory** (16 GB or more is comfortable) and **30 GB
  free** on drive C: for WSL, Docker and the server.
- An **administrator account** on the PC.
- Your **GitHub account** (the code is private).
- **NVIDIA card (optional):** the latest driver from the NVIDIA app or
  nvidia.com. Nothing else: Docker Desktop uses that Windows driver.
- Your videos in one folder, for example `D:\Media`.

## One-step install

1. **Download the installer.** Signed in to GitHub in your browser, open
   <https://github.com/ulisesanon/clean-homemedia/blob/main/install-windows.ps1>,
   click the **download** button (an arrow, top right of the file), and keep it
   in Downloads.
2. **Run it:** right-click `install-windows.ps1` → **Run with PowerShell**,
   and say **Yes** when Windows asks for administrator rights. If Windows
   refuses to run scripts, open PowerShell and run:

   ```powershell
   powershell -ExecutionPolicy Bypass -File $HOME\Downloads\install-windows.ps1
   ```

It shows each step as it goes and asks a few questions:

- **Tailscale** for watching away from home (yes if you use it),
- **Home Wi-Fi**: may phones, tablets and TVs at home open it (normally yes;
  it adds a Windows Firewall rule for ports 3000 and 8000 on private networks),
- **Keep the PC awake** while plugged in (yes for a server),
- **Your videos folder**, in a folder picker (for example `D:\Media`).

Then it:

1. checks for an NVIDIA card and its driver,
2. installs **WSL 2** and **Ubuntu** if they're missing. The first time,
   Windows needs a **restart**: run the installer again afterwards. Ubuntu
   asks you to choose a Linux user name and password (only for Linux; `sudo`
   asks for that password later). When you see a Linux prompt ending in `$`,
   type `exit` and press Enter,
3. installs and starts **Docker Desktop** (accept its terms the first time;
   you don't need a Docker account),
4. installs **Tailscale** if you said yes,
5. inside Ubuntu: installs Git, signs you in to **GitHub** in the browser,
   downloads the code to `~/clean-homemedia`, and runs `install.sh`. That
   checks whether containers can use the graphics card, writes `.env` with a
   generated database password and your settings, makes the backups folder,
   serves the site on your Tailscale address over HTTPS (if you chose
   Tailscale), and builds and starts everything.

The first build takes 10 to 20 minutes. At the end you see something like:

```
==> Done. The media server is running.
    On this computer:   http://localhost:3000
    At home:            http://192.168.1.50:3000
    Away from home:     https://razer.tail1234.ts.net
    Video conversion:   nvenc

    Setup code for the first (administrator) account: K7QX2MPA
```

"Video conversion" says **nvenc** when the NVIDIA card is used and **none**
when the processor is used.

Open the address, create your account with the setup code, then add the
rest of the household under **People**.

### Good to know

- **Run the installer again any time** to update the server (it pulls the
  newest code and rebuilds), change the videos folder, or add Tailscale. It
  never changes the database password once it exists and never deletes
  anything; before changing `.env` it keeps the old one as
  `.env.before-install`.
- **Docker Desktop must be running.** In Docker Desktop, **Settings →
  General** → turn on **Start Docker Desktop when you sign in to your
  computer**. The containers then start by themselves. Docker Desktop only
  starts once someone **signs in to Windows**: after a power cut or a
  Windows update restart, the server is back when you sign in again.
- **Windows drives** (`D:\…`) don't tell Linux about new files, so the
  installer sets the library to re-check every 2 minutes. The Sonarr/Radarr
  webhook (below) makes it instant.
- **Keep a copy of `.env`** in your password manager. It's in
  `~/clean-homemedia/.env` in Ubuntu; in File Explorer, open
  `\\wsl$\Ubuntu\home\` followed by your Linux user name, then
  `clean-homemedia`.
- **Your network must be "Private"** in Windows (Settings → Network &
  internet → your Wi-Fi or Ethernet → Network profile type), or other
  devices can't connect. The installer warns if it isn't.
- **Installer options** (for PowerShell): `-Media D:\Media` skips the folder
  picker, `-Tailscale` / `-NoTailscale` answer that question, `-Yes` takes
  the defaults without asking (it then needs `-Media`), and
  `-Distro <name>` uses another WSL Linux instead of Ubuntu.

## No NVIDIA card?

On a PC with **Intel or AMD graphics only**, or if the installer prints
"Video conversion: none", everything still works: conversions use the
processor. Docker Desktop on Windows can only hand **NVIDIA** cards to
containers, so Intel and AMD graphics aren't used.

What that means in practice:

- Most videos still play straight away. MP4 files with H.264 video play as
  they are, and many others are only **repackaged**, which takes seconds
  even for a whole film and barely uses the processor.
- Real conversions (HEVC/H.265 or 10-bit files, 4K, choosing 720p or 480p,
  or a second audio language) are slower and keep the processor busy. A
  modern laptop processor usually keeps up with one or two at a time.

[no-gpu.md](no-gpu.md) lists the ways to keep it smooth: preferring files
that play directly, converting your library ahead of time, choosing lower
qualities, and keeping converted copies longer.

**An NVIDIA card that says "none":** update the NVIDIA driver in Windows
(NVIDIA app), restart Docker Desktop, then run the installer again. See
"Graphics card (NVIDIA)" in [troubleshooting.md](troubleshooting.md).

## Watch from other devices

- **At home:** on a phone, tablet or laptop on the same Wi-Fi, open the
  "At home" address the installer printed (like `http://192.168.1.50:3000`).
  Give the PC a fixed address in your router so it doesn't change.
- **As an app:** on iPhone/iPad, Safari → Share → **Add to Home Screen**; on
  Android, Chrome → **Install app**.
- **AirPlay:** in Safari on a Mac, iPhone or iPad, the player's AirPlay
  button sends the video to an Apple TV.
- **Away from home:** say yes to Tailscale in the installer (or run it again
  later and say yes). Install Tailscale on your phone, sign in with the same
  account, and open the "Away from home" address
  (`https://<name>.<tailnet>.ts.net`). Before the first time, turn on
  **MagicDNS** and **Enable HTTPS** at
  <https://login.tailscale.com/admin/dns>. Nothing is opened to the
  internet. Inviting family and limiting what they can reach is in
  [security.md](security.md), step 3.

## Requests with Radarr and Sonarr (optional)

"Request title" in the search bar hands movies to **Radarr** and shows to
**Sonarr**, which download them. Run them in Docker Desktop too (see their
documentation; the linuxserver.io images are common), then:

1. Give each app your videos folders, and use the paths **inside its
   container** as root folders. For example, start Radarr with
   `-v /mnt/d/Media/Movies:/movies` and choose `/movies` as its root folder;
   Sonarr with `-v /mnt/d/Media/Shows:/tv` and `/tv`. The Windows folders
   (`D:\Media\Movies`, `D:\Media\Shows`) must be inside the videos folder
   the media server reads. (Their downloads folder needs a mount too; see
   each app's documentation.)
2. Add each app's **address and API key** (Settings → General in the app) to
   `.env`. In the Ubuntu window, `cd ~/clean-homemedia` and `nano .env`, then
   add:

   ```
   RADARR_URL=http://host.docker.internal:7878
   RADARR_API_KEY=paste-radarr-key
   SONARR_URL=http://host.docker.internal:8989
   SONARR_API_KEY=paste-sonarr-key
   ```

   Save with Ctrl O, Enter, then Ctrl X.
3. Apply it: `docker compose up -d`.

When a download finishes, it appears in the library by itself and the
request is marked "available".

**Instant pickup (recommended on Windows drives):** the installer already
put a webhook password in `.env`; see it with
`grep LIBRARY_WEBHOOK_TOKEN .env`. (Wrote `.env` by hand? Add a line
`LIBRARY_WEBHOOK_TOKEN=` followed by a long random password, then run
`docker compose up -d`.) In Sonarr and Radarr: Settings → Connect
→ + → **Webhook**, URL `http://host.docker.internal:8000/api/hooks/library`,
method POST, triggers **On Import** and **On Upgrade**, and put that
password in the **Password** field (any username). The library then checks
the moment a download lands.

## Backups

The database is backed up every night at 3:30 into `~/clean-homemedia/backups`
(inside Ubuntu), and the newest 14 are kept. That's on the same disk as the
database, so also keep a **second copy on another drive**, for example
`D:\media-server-backups`. In the Ubuntu window:

```bash
mkdir -p /mnt/d/media-server-backups
touch /mnt/d/media-server-backups/.media-server-backups
echo 'BACKUP_COPY_HOST_PATH=/mnt/d/media-server-backups' >> .env
docker compose up -d
docker compose run --rm backup once
```

The last command should end with `second copy saved`. Restoring, and
everything else about backups, is in [backups.md](backups.md).

## Updating

Run `install-windows.ps1` again. It downloads the newest code, rebuilds
and restarts, and keeps your settings, accounts and progress. Making a
backup first is a good habit:
`docker compose run --rm backup once` (in Ubuntu, in `~/clean-homemedia`).

## Troubleshooting on Windows

| Problem | What to do |
|---|---|
| WSL won't install ("virtualization") | Turn on virtualization (Intel VT-x / AMD-V, sometimes "SVM") in the BIOS/UEFI setup, then run the installer again |
| "Docker isn't reachable from Ubuntu" | In Docker Desktop, Settings → Resources → **WSL integration**, turn on Ubuntu, click **Apply & restart**, then run the installer again |
| Phones can't open the page | The network must be **Private** (see above), and the firewall rule must exist: run the installer again and say yes to home Wi-Fi |
| Page opens but says it can't reach the backend | Port 8000 is blocked. Same fix as above |
| "Invalid host header" on another device | Its address isn't in `PUBLIC_HOSTNAMES` in `.env`. Run the installer again (it adds the PC's current address) |
| Server gone after a restart | Sign in to Windows and check Docker Desktop opened. Then `docker compose ps` in Ubuntu |
| New videos take a while to appear | Normal on Windows drives (up to 2 minutes). Use the Sonarr/Radarr webhook for instant pickup |
| Very slow build or start | The code must be inside Ubuntu (`~/clean-homemedia`), not on `C:` or `D:`. The installer puts it there |

More in [troubleshooting.md](troubleshooting.md).

## By hand (if you'd rather not use the installer)

These steps do what the installer does, in case it stops somewhere and you
want to see what it does.

### 1. Install the tools (once)

1. **NVIDIA driver** (only with an NVIDIA card): install the latest one with
   the NVIDIA app. It includes what WSL 2 needs.
2. **WSL 2:** open PowerShell as administrator and run `wsl --install`.
   Restart when asked. This installs Ubuntu; open it once from the Start
   menu and choose a Linux user name and password.
3. **Docker Desktop:** install it from docker.com. In **Settings → General**,
   make sure **Use the WSL 2 based engine** is on, and turn on **Start Docker
   Desktop when you sign in**. In **Settings → Resources → WSL integration**,
   turn it on for Ubuntu.
4. **Git and the GitHub app**, in the Ubuntu window:

   ```bash
   sudo apt update && sudo apt install -y git gh
   ```

With an NVIDIA card, check Docker can see it:

```bash
docker run --rm --gpus all -e NVIDIA_DRIVER_CAPABILITIES=compute,video,utility fedora:45 nvidia-smi -L
```

It should name your card. If it fails, the server uses the processor.

### 2. Get the code

In the **Ubuntu** window (not PowerShell), so the files live on the fast
Linux disk:

```bash
gh auth login
gh repo clone ulisesanon/clean-homemedia ~/clean-homemedia
cd ~/clean-homemedia
```

### 3. Run the installer part that's in Linux

```bash
./install.sh
```

It asks the same questions as above (it understands `D:\Media` as well as
`/mnt/d/Media`). Options: `./install.sh --help`.

### 3b. Or write the settings yourself

If you'd rather not run `install.sh` at all, create `.env` (`nano .env`):

```
# Choose your own database password before the first start.
POSTGRES_PASSWORD=pick-a-long-password

# Where your videos are. D:\Media is /mnt/d/Media here.
MEDIA_HOST_PATH=/mnt/d/Media
LIBRARY_RESCAN_SECONDS=120

# Faster web page for everyday use.
FRONTEND_MODE=production

# With an NVIDIA card that passed the check above (otherwise leave this out):
COMPOSE_FILE=docker-compose.yml:docker-compose.nvidia.yml

# Phones and TVs at home: the PC's address (PowerShell: ipconfig, "IPv4 Address").
BIND_ADDRESS=0.0.0.0
PUBLIC_HOSTNAMES=192.168.1.50

# Optional: posters and details (free key from themoviedb.org).
TMDB_API_KEY=
```

Then:

```bash
mkdir -p backups
docker compose up -d --build
docker compose logs backend | grep "setup code"
```

For phones and TVs at home, also allow ports 3000 and 8000 on **private**
networks in Windows Defender Firewall (Advanced settings → Inbound rules).
For Tailscale, first install it (`winget install Tailscale.Tailscale` in
PowerShell, or from <https://tailscale.com/download>) and sign in from its
icon by the clock. Then follow [security.md](security.md) step 2 (run the
`tailscale serve` commands in PowerShell as administrator).
