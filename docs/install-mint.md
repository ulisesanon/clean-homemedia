# Installing on a Dell (Linux Mint, bare metal)

This sets Fluker up on a **Dell Latitude 5410** (or similar) running
**Linux Mint**, so it can serve the house: library, Live TV, requests, and
watching on phones, tablets and TVs. No virtual machine — Docker runs
directly on Mint.

**Time:** about 20–40 minutes the first time (mostly downloads).

**You need:**
- Linux Mint already installed on the Dell (plugged into power and Wi‑Fi or Ethernet).
- About **20 GB** free for Docker images plus space for your videos.
- Your **GitHub** account (the repository is private).
- Optional: the folder where your movies/shows already live.

The Latitude 5410 has **Intel graphics** (no NVIDIA card). Conversion uses
the processor for now (`TRANSCODE_HW_ACCEL=none`). That is fine for a small
household; hardware Intel conversion (`vaapi`) is supported in the code but
not fully tested yet.

---

## One-line install

Open **Terminal** on the Dell and paste this **one line** (it asks for your
password when it needs `sudo`, and for GitHub sign-in if you are not signed
in yet):

```bash
sudo apt-get update -y && sudo apt-get install -y curl git gh && (gh auth status || gh auth login) && gh repo clone ulisesanon/clean-homemedia ~/clean-homemedia -- -b cursor/living-room-library-ui && cd ~/clean-homemedia && bash scripts/install-mint.sh
```

If Mint says it cannot find the `gh` package, install the GitHub CLI first
from <https://github.com/cli/cli/blob/trunk/docs/install_linux.md>, then run
the same line again (or only from `gh auth login` onward).

### If Docker install says “held broken packages”

Mint’s name (for example `wilma` / `xia`) is not a Docker suite. The
installer must use the **Ubuntu** name underneath (`noble` on Mint 22,
`jammy` on Mint 21). Paste this, then re-run `bash scripts/install-mint.sh`
from `~/clean-homemedia`:

```bash
# Mint 22 → noble. On Mint 21, change noble to jammy.
sudo rm -f /etc/apt/sources.list.d/docker.list /etc/apt/sources.list.d/docker.sources
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release; echo ${UBUNTU_CODENAME:-noble}) stable" | sudo tee /etc/apt/sources.list.d/docker.list
sudo apt-get update -y
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker "$USER"
```

Then log out and back in (or reboot) so the `docker` group applies, and
continue with the Fluker installer.

What that does, in order:
1. Installs curl, git and the GitHub CLI.
2. Signs you into GitHub if needed.
3. Downloads the household branch into `~/clean-homemedia`.
4. Installs Docker if missing, writes a starter `.env`, and starts the server
   so it comes back after a reboot.

When it finishes, open <http://localhost:3000> on the Dell. From a phone on
the same Wi‑Fi, use `http://YOUR-DELL-IP:3000` (the script prints the
address).

**Create the first account.** The page asks for a **setup code** that only
appears in the server log:

```bash
cd ~/clean-homemedia && docker compose logs backend | grep -i "setup code"
```

---

## Point it at your real videos

Edit settings:

```bash
nano ~/clean-homemedia/.env
```

Set `MEDIA_HOST_PATH` to your library folder, for example:

```
MEDIA_HOST_PATH=/home/ulises/Media
```

or an external drive Mint has mounted, for example
`/media/ulises/MyPassport/Movies`. Save (Ctrl+O, Enter, Ctrl+X), then:

```bash
cd ~/clean-homemedia
docker compose -f docker-compose.yml -f docker-compose.mint.yml up -d
```

Videos appear by themselves (no Scan button). External drives are noticed
within a few minutes if Mint does not report every file change.

---

## Step-by-step (if you prefer not to use the one-liner)

### 1. Tools

```bash
sudo apt-get update -y
sudo apt-get install -y curl git gh
gh auth login
```

### 2. Get the code

```bash
gh repo clone ulisesanon/clean-homemedia ~/clean-homemedia -- -b cursor/living-room-library-ui
cd ~/clean-homemedia
```

### 3. Run the installer

```bash
bash scripts/install-mint.sh
```

Or do it by hand: install Docker from <https://get.docker.com>, copy the
`.env` example from [install-razer.md](install-razer.md) (skip the NVIDIA
parts), set `FRONTEND_MODE=production`, `BIND_ADDRESS=0.0.0.0`, and your
Dell’s IP in `PUBLIC_HOSTNAMES`, then:

```bash
mkdir -p backups
docker compose -f docker-compose.yml -f docker-compose.mint.yml up -d --build
```

---

## Watch from other devices

1. Give the Dell a **fixed address** in your router if you can (so the IP
   does not change).
2. On a phone/TV on the same Wi‑Fi: `http://192.168.x.x:3000` (the IP the
   installer printed, also in `.env` under `PUBLIC_HOSTNAMES`).
3. **Firewall:** if Mint’s firewall is on and phones cannot connect:

   ```bash
   sudo ufw allow 3000/tcp
   sudo ufw allow 8000/tcp
   sudo ufw reload
   ```

4. **As an app:** iPhone Safari → Share → **Add to Home Screen**; Android
   Chrome → **Install app**.
5. **Away from home:** install **Tailscale** on the Dell and on their phone,
   sign both in (invite them from the Tailscale admin if needed), then on the
   Dell run one command to put the Tailscale address into `.env`, turn on
   HTTPS serve, and restart Fluker:

   ```bash
   cd ~/clean-homemedia
   bash scripts/sync-tailscale-env.sh --serve --restart
   ```

   It prints a link like `https://dell.tailXXXX.ts.net` — that’s what you
   send them. Prefer Tailscale over opening the server to the whole internet.
   More detail: [security.md](security.md).

---

## Keep the Dell awake

In Mint: **Power Management** → when plugged in, set sleep / turn off display
so the machine does **not** sleep while serving. Keep the lid open or set
“do nothing” when the lid is closed if you leave it closed on a desk.

---

## Everyday commands

Always from `~/clean-homemedia`:

| Goal | Command |
|---|---|
| Status | `docker compose -f docker-compose.yml -f docker-compose.mint.yml ps` |
| Logs | `docker compose -f docker-compose.yml -f docker-compose.mint.yml logs -f backend` |
| Stop | `docker compose -f docker-compose.yml -f docker-compose.mint.yml down` |
| Start again | `docker compose -f docker-compose.yml -f docker-compose.mint.yml up -d` |
| Update | `git pull` then `docker compose -f docker-compose.yml -f docker-compose.mint.yml up -d --build --force-recreate` |

Optional: posters and “Request title” (TMDB / Radarr / Sonarr) — same `.env`
keys as in [install-razer.md](install-razer.md). Live TV:
[livetv/README.md](../livetv/README.md). Backups: [backups.md](backups.md)
(make sure `id -u` is `1000` for the first account on Mint).

### If the database container is “unhealthy”

Postgres 18+ needs its volume at `/var/lib/postgresql` (this repo’s
`docker-compose.yml` already does that). On a **brand-new** Dell install with
no library data in the database yet, remove the empty broken volume and
start again:

```bash
cd ~/clean-homemedia
git pull
docker compose -f docker-compose.yml -f docker-compose.mint.yml down
docker volume rm clean-homemedia_pgdata
docker compose -f docker-compose.yml -f docker-compose.mint.yml up -d --build
```

To see why it failed: `docker compose logs db`.

If something else fails, see [troubleshooting.md](troubleshooting.md).
