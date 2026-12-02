# Setting up homemedia (beginner guide)

This guide turns your old laptop into a music server and gets your iPhone
playing from it, including offline downloads and CarPlay. You don't need to
know how to code. Every command is copy and paste.

**Time:** about 1 hour, most of it waiting.

**You need:**
- The old laptop, plugged into power. This guide assumes a **Dell Latitude
  7000-series**, but any 64-bit laptop works.
- A USB stick, **8 GB or bigger**. It will be erased.
- Your Mac and your iPhone.
- **For videos, more storage.** The laptop's own drive is fast but small
  (usually 256–512 GB): fine for music, quickly filled by movies. Either:
  - **Swap in a bigger internal drive (recommended):** Latitude 7000s use a
    standard **M.2 SSD** behind the bottom panel. A **2 TB** one keeps
    everything in one box. Do it **before** installing Ubuntu, which then
    goes onto the new drive. Check the exact drive type for your model first.
  - **Or use a USB 3 external drive** (2 TB is plenty for now).

**A network cable or Wi-Fi?** Wi-Fi is fine to start. A cable to the router
is more reliable when several people watch at once. With Starlink:
- **Gen 3 router** (comes with the current Standard kit): it has **two
  Ethernet ports** on the back, so plug the laptop in with an ordinary cable.
- **Gen 2 router** (older, rectangular dish) and **Starlink Mini**: no cable
  port. The Gen 2 router needs Starlink's **Ethernet Adapter** (about $25).

> ⚠️ **Installing Ubuntu erases everything on the laptop**, Windows included.
> Copy off anything you want to keep first.

**Quick checks before you start** (on the laptop, still in Windows):
- **It needs a 64-bit processor.** Press the Windows key, type *About your PC*,
  and look at *System type*. It should say "64-bit". Nearly every laptop from
  2010 or later is. If it says 32-bit, stop and tell me, because Ubuntu won't
  install.
- **Two settings in the Dell setup screen.** Restart the laptop and tap **F2**
  as soon as the Dell logo appears. This opens the setup screen (BIOS). Then:
  1. **Battery:** an old laptop plugged in 24/7 keeps its battery at 100%, and
     old batteries can swell over time. Find the battery charging setting. On
     most Latitudes it's under **Power Management** (or **Power**), called
     **Primary Battery Charge Configuration** or **Battery Charge
     Configuration**. Choose **Primarily AC Use**, or **Custom** with charging
     stopping at **80%**.
  2. **Disk mode:** under **System Configuration** (or **Storage**), find
     **SATA Operation** (or **SATA/NVMe Operation**). If it says **RAID On**,
     change it to **AHCI**. Otherwise the Ubuntu installer may not see the
     drive at all. (This would stop Windows from starting, which doesn't
     matter, since Ubuntu replaces it.)
  3. **Apply**, then **Exit**.

  Glance at the laptop now and then: if the case starts bulging, unplug it
  and replace the battery.

---

## Part 1: Make the install USB (on your Mac)

1. Download **Ubuntu Server 24.04 LTS** from <https://ubuntu.com/download/server>.
   Click the green "Download" button. It's a big `.iso` file of about 2–3 GB.
2. Download and install **balenaEtcher** from <https://etcher.balena.io>.
3. Plug the USB stick into your Mac and open balenaEtcher:
   **Flash from file** → pick the Ubuntu `.iso` → **Select target** → pick
   your USB stick → **Flash!** Your Mac will ask for your password.
4. When it says "Flash Complete", eject the USB stick.

## Part 2: Install Ubuntu on the laptop

1. Plug the USB stick into the laptop and turn it on. Immediately tap the
   **boot menu key** over and over. It depends on the brand:

   | Brand | Key |
   |---|---|
   | Dell | F12 |
   | HP | Esc, then F9 |
   | Lenovo | F12 (or the tiny "Novo" button) |
   | Acer / ASUS | F12 / Esc |
   | Toshiba | F12 |

2. Choose the USB stick from the menu, then **Try or Install Ubuntu Server**.
3. Go through the installer. Use the arrow keys, Space and Enter:
   - **Language / keyboard:** English / your layout.
   - **Type of install:** Ubuntu Server (the default).
   - **Network:** Easiest with the laptop plugged into the Starlink router by
     cable: it connects by itself. For Wi-Fi, pick the Wi-Fi adapter → *Edit
     Wi-Fi* → enter your network name and password.
   - **Proxy / mirror:** leave as is, then Done.
   - **Storage:** *Use an entire disk* → Done → **Continue**. This is the
     step that erases Windows.
   - **Profile:**
     - Your name: anything
     - **Your server's name: `homemedia`** (use exactly this; the rest of the guide assumes it)
     - Username and password: pick some and **write them down**. This is how
       you'll log into the laptop.
   - **Ubuntu Pro:** Skip for now.
   - **SSH:** ✅ check **Install OpenSSH server**. This is important: it lets
     you control the laptop from your Mac.
   - **Featured snaps:** don't pick any → Done.
4. Wait for it to finish, choose **Reboot Now**, and pull out the USB stick
   when it asks.
5. When you see `homemedia login:`, type your username, press Enter, then
   type your password and press Enter. Nothing shows while you type the
   password; that's normal.
6. Type this and press Enter to see the laptop's address on your network:

   ```bash
   hostname -I
   ```

   Write down the first number, something like `192.168.1.42`.

From here on you can use your Mac. The laptop can sit in a corner with the
lid closed.

## Part 3: Install homemedia (from your Mac)

1. On your Mac open **Terminal**: press ⌘+Space, type Terminal, press Enter.
2. Connect to the laptop. Use your laptop username and the address from
   Part 2:

   ```bash
   ssh YOUR-USERNAME@192.168.1.42
   ```

   Type `yes` if it asks about a fingerprint, then your laptop password.
   Everything you type now runs **on the laptop**.

3. Install the GitHub tool and log in. homemedia's code lives in your private
   GitHub repo, so the laptop needs permission to download it:

   ```bash
   sudo apt update && sudo apt install -y gh git
   ```

   ```bash
   gh auth login
   ```

   Answer: **GitHub.com** → **HTTPS** → **Yes** → **Login with a web browser**.
   It shows an 8-character code. On your Mac go to
   <https://github.com/login/device>, enter the code and approve.

4. Download homemedia and run the installer:

   ```bash
   gh repo clone ulisesanon/homemedia && cd homemedia
   ```

   ```bash
   sudo ./install.sh
   ```

   It asks for:
   - a **username and password for the music app**. These can be different
     from your laptop login. You'll type them into the iPhone app.
   - whether to set up a **shared folder**: say **Y**. This lets you drag
     music in from Finder.
   - a **TMDB key** for movie posters and details (optional; press Enter to
     skip). Get one free at themoviedb.org → Settings → API. Paste it only
     into the installer, never into a chat or email.
   - if a **USB drive** is plugged in, whether to keep your videos on it.
     Type its number, or press Enter to skip. Nothing is erased unless you
     type `ERASE` when asked.
   - **your name and a password for the homemedia app** (at least 8
     characters). This is your admin login for the video app, separate from
     the music app password.
   - a **household PIN** (4–8 digits), needed to leave a kids profile.

   When it finishes it prints your addresses. Then restart the laptop once:

   ```bash
   sudo reboot
   ```

5. Check it worked: on your Mac open <http://homemedia.local:4533/status> in
   Safari and log in with the music app username and password. You'll see a
   page with your song counts, which are all 0 for now.
   (<http://homemedia.local:4533> itself is the homemedia video app.)

## Part 4: Add your music (from your Mac)

1. In Finder, press **⌘K** (Go → Connect to Server) and enter:

   ```
   smb://homemedia.local/media
   ```

2. Log in with your **laptop username** and the **music app password** you
   picked in the installer.
3. Open the **music** folder and drag your albums in. A tidy layout works best:

   ```
   music/
     Artist Name/
       Album Name/
         01 First Song.mp3
         02 Second Song.mp3
         cover.jpg
   ```

   Folder names matter less than the **tags inside the files** (artist,
   album, title, track number), which is what homemedia reads. If your tags
   are messy, the free app **MusicBrainz Picard** fixes them automatically.

4. New music shows up within 15 minutes, or open the status page and click
   **Scan for new music & videos**.

Supported formats: MP3, AAC/M4A (including Apple Lossless), FLAC, Ogg, Opus,
WAV, AIFF.

## Part 5: Set up your iPhone

1. Install **Amperfy** from the App Store. It's free.
2. Open it and enter:
   - **Server URL:** `http://homemedia.local:4533`
   - **Username / password:** your music app login
3. Tap **Login**. Amperfy downloads your library list, which takes a moment
   the first time.

Now you can:
- **Play anything** while you're on home Wi-Fi.
- **Download for offline:** long-press an album or playlist → Download.
  Downloaded music plays anywhere, even in airplane mode.
- **CarPlay:** plug in or connect to your car, and Amperfy shows up on the
  car screen automatically.
- **Favorites and playlists** are saved on your server, so they survive if
  you switch phones.

## Part 6: Listen away from home (Tailscale)

Right now streaming only works at home, though downloaded music plays
anywhere. To stream over cellular, use **Tailscale**. It's free and connects
your phone to your laptop securely without opening up your home network to
the internet.

1. On the laptop (in your Mac's Terminal, connected with `ssh` as before):

   ```bash
   curl -fsSL https://tailscale.com/install.sh | sh
   ```

   ```bash
   sudo tailscale up
   ```

   It prints a link. Open it on your Mac and sign up or log in. Signing in
   with Apple or Google works.

   **Then stop the server being logged out after 6 months.** Tailscale makes
   each device sign in again every 180 days by default, which would silently
   cut off remote access to an unattended server. Open
   <https://login.tailscale.com/admin/machines>, click **⋯** next to
   `homemedia`, and choose **Disable key expiry**.

2. On your iPhone, install the **Tailscale** app, log in with the **same
   account**, and switch it on.
3. In Amperfy, change the server URL to:

   ```
   http://homemedia:4533
   ```

   This address works both at home and away, as long as Tailscale is on.
   (The short name `homemedia` relies on Tailscale's **MagicDNS**, which is
   on by default.) For an `https://` address instead, see step 2 of
   [SECURITY.md](SECURITY.md).

### If your internet is Starlink

- **Tailscale is required, not just recommended.** Starlink shares one
  internet address between many customers, so the usual "open a port on your
  router" approach can't work at all. Tailscale gets around that.
- Usually Tailscale connects your phone straight to the laptop. Sometimes it
  has to route through one of its relay servers, which is a bit slower.
  Playback still works.
- **Upload speed limits streaming away from home.** Starlink's standard plan
  usually gives about 5–25 Mbps of upload, often less in the evening. That's
  plenty for music (lossless uses about 1 Mbps) and enough for about 1–2
  people watching video remotely at once. Watching at home doesn't use your
  Starlink connection at all.
- To check your upload speed, run a test at <https://speedtest.net> on any
  device at home, ideally in the evening, and note the **Upload** number.

## Part 7: Videos (Infuse)

Movies and TV shows go in the **videos** folder of the same shared folder.
Follow **[VIDEOS.md](VIDEOS.md)** to name them so posters show up and to
connect Infuse.

**Optional:** to have your rips renamed and organised automatically, add
Radarr (movies) and Sonarr (TV) as library managers: see **[ARR.md](ARR.md)**.

## Part 8: Security

The installer already turns on a firewall, a limit on password guessing,
automatic security updates and nightly backups. Four short steps need you,
including HTTPS and logging in with a key: see **[SECURITY.md](SECURITY.md)**.

---

## Everyday stuff

**Update homemedia** when new features are added:

```bash
ssh YOUR-USERNAME@homemedia.local
```

```bash
cd ~/homemedia && git pull && sudo ./install.sh
```

Your settings, playlists and favorites are kept.

**Change settings** such as your password or scan interval:

```bash
sudo nano /etc/homemedia/config.toml
```

Save with Ctrl+O, Enter, then Ctrl+X. Then restart:

```bash
sudo systemctl restart homemedia
```

**If you changed the password,** the shared folder keeps its own copy, so set
it there too (use your laptop username; it asks for the new password twice):

```bash
sudo smbpasswd YOUR-USERNAME
```

Then update the password in Amperfy and Infuse.

## Something's wrong?

| Problem | Try |
|---|---|
| The Ubuntu installer can't find a disk | In the Dell setup screen (F2), set **SATA Operation** to **AHCI** (see the checks at the top) |
| `homemedia.local` doesn't work | Use the number address from `hostname -I` instead, like `http://192.168.1.42:4533` |
| The status page (`/status`) won't load | Check whether it's running with `sudo systemctl status homemedia`. See errors with `sudo journalctl -u homemedia -n 50` |
| Songs are missing | Make sure they're inside the **music** folder, then click *Scan for new music & videos*. Unusual formats such as WMA are skipped |
| Wrong artist or album names | Fix the file tags with MusicBrainz Picard, then rescan |
| Amperfy says wrong password | Use the **music app** login, not your laptop login |
| Amperfy or Infuse says "too many wrong passwords" | That device typed a wrong password 10 times. Wait 15 minutes, then try again with the right one |
| Amperfy won't accept an `http://` address | Set up HTTPS (step 2 of [SECURITY.md](SECURITY.md)) and use the `https://` address |
| Remote access stopped working after months | Tailscale key expiry: sign the server in again with `sudo tailscale up`, then **Disable key expiry** (Part 6) |
| The laptop turns off when the lid closes | Run `sudo reboot` once after installing |
