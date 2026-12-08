# Keeping the media server secure

The server is built so that **only your household, on devices you approve,
can reach it.** This page lists what already protects it, the few steps
that need you, and what to do when something goes wrong. Everything is
written for the way you run it: on a home connection through Starlink, with
Tailscale for remote access.

## What's already in place

| Protection | What it does |
|---|---|
| **Not on the internet** | Starlink's connection doesn't accept incoming connections (it's behind what's called carrier-grade NAT), and the server never asks it to. Out of the box the server only answers the computer it runs on (`BIND_ADDRESS=127.0.0.1`); remote access goes through Tailscale, which is encrypted and only admits devices you've signed in |
| **Sign-in for everything** | Every request needs a signed-in account, including video, pictures, subtitles and Watch Party. The only exceptions are the health check, the sign-in page itself (the Who's watching tiles and Add profile) and the download-finished webhook (which has its own password) |
| **First account protected** | Creating the first (administrator) account needs the **setup code** printed in the server's log, so nobody else on your network can claim a new server before you |
| **PINs stored safely** | Only a slow, salted scrypt hash is stored (OWASP's recommended settings), never the PIN (or an old password). The sign-in cookie can't be read by page scripts (HttpOnly) and isn't sent to other websites (SameSite); only a hash of it is stored |
| **PIN-guessing limit** | After 10 wrong PINs for one profile (counted together across sign-in, Forgot PIN, Admin search and PIN changes) within 15 minutes, sign-in to that account pauses for 15 minutes; 30 wrong PINs within a day start a pause too, so slow, steady guessing is caught as well. If it happens again within a week, the pause is 1 hour, then 1 day each time. After the first day (which allows a few dozen more), a guesser gets at most about 30 tries a day: a 4-digit PIN would then take months on average instead of about 5 days, and a 6-digit PIN decades, so 6 digits are the safer choice for adults. The count is saved in the database, so restarting the server doesn't reset it, and the right PIN clears it. Browsers that have signed in to the account before are the exception: each of those has its own limit, so someone guessing can't lock the household out. The count is per account, not per network address, because behind Docker and Tailscale every device looks like the same address (and an address passed along by a proxy could be faked to guess without limit). Password checks also run at most two at a time, so a flood of attempts can't exhaust the server's memory |
| **Changing a PIN** | Changing or removing your own PIN asks for the current one, so a phone or TV someone left signed in can't be used to take the profile over. A new PIN signs that person out on every other device. Kids can't change their own; the administrator resets any profile's PIN from the People page, or with **Forgot PIN**, which needs the administrator's PIN |
| **The administrator always has a PIN** | There is one administrator, and their profile can't be opened with a tap: setting up needs a PIN, it can't be removed, and administrator rights only go to a profile that has one. Approving something for someone else (Forgot PIN, Admin search on a kids' profile) needs that PIN too. An Admin search unlock ends early if the administrator changes their PIN or hands over the role |
| **Admin-only actions** | Only the administrator changes or removes people and hands over the role (changes to who is administrator happen one at a time, so two at once can't undo each other). Kids' profiles only see titles rated for their age (unrated titles are hidden), can't use Live TV or request titles, and this is enforced by the server, not just hidden on the page. In a Watch Party, every message about the video is checked against each viewer's kids' lock |
| **Other websites kept out** | A page you visit elsewhere can't make your browser use the server: requests from other websites are refused (Origin and Sec-Fetch-Site checks, a host-name check against DNS rebinding, and no framing of the page inside other sites) |
| **Secrets stay on the server** | The TMDB key and the Radarr/Sonarr keys live only in `.env`. Live TV provider addresses (which usually contain the account's login) never reach the browser or the logs: streams are relayed through short-lived tokens |
| **Restricted containers** | The backend runs as an unprivileged user with every Linux capability dropped and no way to gain new ones; its code and your media are mounted read-only. If a booby-trapped video ever exploited a bug in FFmpeg, it would get only those limited rights |
| **Database kept private** | PostgreSQL only answers the computer it runs on (`127.0.0.1:5432`), never the network |
| **Nightly backups** | The database (accounts, watch progress, catalog, requests) is backed up every night and the last 14 kept, with an optional second copy on another drive. See [backups.md](backups.md) |
| **Automatic checks and updates** | Every code change is tested before it's merged, and Dependabot proposes dependency updates (including security fixes) once a month. See [checks.md](checks.md) |

**Everything stays at home.** The server uses no cloud storage and no cloud
backups. The only outside services are Tailscale (remote access), TMDB
(posters and details) and, if you use them, your Live TV provider and the
download apps you run yourself.

## Steps that need you

### 1. Turn on two-step sign-in for your Tailscale account (5 minutes)

Whoever controls your Tailscale account can reach your server. If you signed
in to Tailscale with Apple or Google, turn on two-step verification **for
that account** if it isn't already on:
- **Apple:** iPhone Settings → your name → **Sign-In & Security** → Two-Factor Authentication
- **Google:** <https://myaccount.google.com/security> → **2-Step Verification**

### 2. Use HTTPS for remote access (15 minutes)

Over Tailscale the connection is already encrypted between devices. HTTPS
adds a proper certificate on top, which lets the browser treat the site as
secure: the sign-in cookie is then only ever sent encrypted, and "Add to Home
Screen" and AirPlay work as on a normal website.

The web page and the backend are two addresses (the page on port 3000, the
backend on 8000, and the page always looks for the backend on port 8000 of
its own host name), so Tailscale is told to serve both.

1. Open the Tailscale admin page <https://login.tailscale.com/admin/dns>:
   make sure **MagicDNS** is on, and under **HTTPS Certificates** click
   **Enable HTTPS**.
2. On the server computer (a Terminal on the Mac, PowerShell as administrator
   on the Razer, or an `ssh` session to a Linux server), tell Tailscale to
   serve the page on the standard HTTPS port and the backend on 8000:

   ```bash
   tailscale serve --bg 3000
   tailscale serve --bg --https=8000 8000
   ```

   The first command prints your address, something like
   `https://razer.tail1234.ts.net`. (On the Mac, if `tailscale` isn't found,
   use `/Applications/Tailscale.app/Contents/MacOS/Tailscale` instead.)
3. Tell the server its new name. In `.env`, add the host name (without
   `https://`) to `PUBLIC_HOSTNAMES` and turn on secure cookies:

   ```
   PUBLIC_HOSTNAMES=razer.tail1234.ts.net
   COOKIE_SECURE=true
   ```

   (If you already list home addresses there, separate them with commas.)
   `BIND_ADDRESS` can stay at `127.0.0.1`: Tailscale talks to the server on
   the same computer, so nothing needs to be opened to the home network.
4. Apply it: `docker compose up -d` (on the Razer, in the Ubuntu window in
   `~/clean-homemedia`). The installers can do steps 2 to 4 for you on
   Windows and Fedora: answer yes to Tailscale.
5. On your phone or laptop, with Tailscale on, open
   `https://razer.tail1234.ts.net`. Sign in, play something, and if you use
   Watch Party, check that joining a room works too.

It keeps working after restarts. To see what's served: `tailscale serve
status`. To turn it off: `tailscale serve --https=443 off` and
`tailscale serve --https=8000 off`.

**At home**, the simplest and safest option is to use the same Tailscale
address on every device, phones and TVs included (install Tailscale on
them). Then nothing is ever opened on the home network. If you'd rather
open it to the home Wi-Fi as well (`BIND_ADDRESS=0.0.0.0`, see
[install.md](install.md)), remember that then anyone on your
Wi-Fi can reach the sign-in page, and that connection is plain `http`.

### 3. When family members join

Family members install Tailscale on their devices and you invite them
(admin page → **Users** → **Invite users**). To make sure they can only reach
the media server and nothing else on your network:

1. Open <https://login.tailscale.com/admin/acls>. If you've never changed
   the policy (it has one rule that accepts everything), replace it with
   the one below. If you've added rules of your own, keep them and add
   only the `tagOwners` entry and the second `acls` rule.

   ```json
   {
     "tagOwners": { "tag:mediaserver": ["autogroup:admin"] },
     "acls": [
       { "action": "accept", "src": ["autogroup:admin"], "dst": ["*:*"] },
       { "action": "accept", "src": ["autogroup:member"], "dst": ["tag:mediaserver:443,8000"] }
     ]
   }
   ```

2. Go to **Machines** → the server → **⋯** → **Edit ACL tags** → add
   `tag:mediaserver`.

You (the admin) keep full access. Everyone else can only use the media
server. Tagging the server also turns off Tailscale's key expiry for it, so
it never gets logged out.

Then add each person under **People** in the app, with a kids' profile
where it fits. Each person has their own password; you never need to share
yours.

### 4. Log in to a Linux server with a key instead of a password (10 minutes)

This applies when the server runs on a Linux machine you reach with `ssh`.
(On the Mac or the Razer you work at the keyboard, so skip this.) It stops
anyone on your Wi-Fi or Tailscale network from guessing the server's login
password.

1. **On your Mac**, in Terminal, create a key (press Enter at each question):

   ```bash
   ssh-keygen -t ed25519
   ```

2. Copy it to the server (use the server's user name and address; it asks
   for the password one last time):

   ```bash
   ssh-copy-id YOUR-USERNAME@server-name
   ```

3. Check it works: this should log you in **without** asking for a password.

   ```bash
   ssh YOUR-USERNAME@server-name
   ```

4. Now, **on the server** (you're logged in from step 3), turn off password
   logins:

   ```bash
   echo "PasswordAuthentication no" | sudo tee /etc/ssh/sshd_config.d/10-mediaserver.conf
   sudo systemctl reload ssh
   ```

5. **Before closing this window,** open a new Terminal window and run step 3
   again. If it logs you in, you're done.

If you ever lose your Mac, you can still log in at the server itself with
its keyboard and screen.

### 5. Keep the computer itself updated

The code's dependencies are watched by Dependabot, but the computer the
server runs on needs its own updates:
- **Mac:** System Settings → General → Software Update → turn on automatic
  updates. Keep OrbStack updated (it asks).
- **Razer (Windows):** keep Windows Update on, and update Docker Desktop
  when it asks.
- **Linux:** `sudo apt install unattended-upgrades` installs security fixes
  daily by itself.

Once a month or so, also fetch the newest versions of the containers'
starting images (PostgreSQL, Node, Fedora) and rebuild:

```bash
docker compose pull && docker compose up -d --build
```

### 6. Keep a second copy of the backups (10 minutes, recommended)

The nightly backups live on the same disk as the database, so a failed disk
would take them too. Plug in a second drive and follow "A second copy on
another drive" in [backups.md](backups.md). Also keep a copy of `.env` in
your password manager: it holds the database password, without which a
backup can't be restored.

## Forgot the administrator PIN?

The administrator's PIN can't be reset with **Forgot PIN** (that needs the
administrator's own PIN). Reset it from the server computer instead. Paste
these lines together, replacing `ulises` with the administrator's user name:

```bash
docker compose exec -T db sh -c 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB"' <<'SQL'
UPDATE users SET uses_pin = FALSE, password_login = FALSE WHERE username = 'ulises' AND is_admin;
DELETE FROM user_sessions WHERE user_id = (SELECT id FROM users WHERE username = 'ulises');
DELETE FROM known_devices WHERE user_id = (SELECT id FROM users WHERE username = 'ulises');
SQL
docker compose restart backend
docker compose logs backend | grep "setup code"
```

It should print `UPDATE 1`, two `DELETE …` lines, and then a line with a
new **setup code**. On the web page, tap the administrator's tile: it asks
for that setup code and a new PIN. Until then the profile can't be opened
at all (an administrator without a PIN never opens with a tap), and every
browser signed in to it has been signed out.

(Older versions of this guide stored a new password hash directly. With
PINs that's no longer enough: the steps above are the supported way.)

## Restore a backup

See [backups.md](backups.md): it covers going back to last night's backup,
and starting again on a new computer.

## Choices made on purpose

- **No cloud storage or cloud backups.** Everything stays on the computer
  and the drives plugged into it.
- **No port forwarding, no public address.** Starlink doesn't allow it, and
  it isn't needed: Tailscale reaches the server from anywhere.
- **HTTPS only through Tailscale.** A public certificate would need a public
  domain name and an open port. Tailscale's certificates are real ones,
  limited to devices on your Tailscale network, which is what we want.
- **No disk encryption on the server.** An encrypted disk needs a password
  at every start, so after a power cut the server would wait until someone
  typed it. Nothing sensitive lives on the server besides your media and
  your household's watch history.
- **Anyone at home can add a profile, adult ones included** (Ulises,
  2026-12-07). The Who's watching screen has "Add profile" so family
  members can set themselves up, and an adult profile sees every title. So
  a child who knows how could make an adult profile and watch past the kids'
  lock. Accepted for now: it needs to be on the home network or Tailscale.
  If that becomes a problem, the planned fix is that new profiles start as
  kids' profiles and an adult one needs the administrator's PIN.
- **The frontend container still runs as root** (the backend doesn't). It
  only serves the page and holds no secrets; it's on the list to tighten.
