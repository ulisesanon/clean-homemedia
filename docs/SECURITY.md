# Keeping homemedia secure

homemedia is built so that **only you, your household and devices you approve
can reach it.** This page explains what's already protecting it and the few
steps that need you.

## What's already in place

The installer sets all of this up for you:

| Protection | What it does |
|---|---|
| **Not on the internet** | Starlink doesn't let outside connections in, and homemedia never asks it to. Remote access only goes through Tailscale, which is encrypted and only admits devices you've approved |
| **Firewall** | The server only answers devices on your home network or on Tailscale. Everything else coming in is blocked |
| **Password-guessing limit** | After 10 wrong passwords from one device within 15 minutes, that device is blocked for 15 minutes. Covers the music apps, the status page, the video share and the homemedia app's passwords and PINs |
| **App logins stored safely** | Profile passwords and PINs are stored as scrambled "hashes" (scrypt), never as the password itself. Logins last 30 days and are kept in a cookie scripts can't read; the server only stores a scrambled copy of it. Changing a profile's password logs it out everywhere |
| **Admin-only actions** | Only admin profiles can add, change or delete profiles, set the household PIN, start a scan or open the status page. Kids profiles only see family-rated titles and need the household PIN to leave |
| **TMDB key kept private** | The key for posters and details is only in the settings file, which only the server and administrators can read. It's never written to logs |
| **Restricted service** | homemedia runs as its own limited user, can only write to its own data folder, and can't gain extra rights. That protects the laptop if a bug, or a malicious video file, ever took over the process |
| **Read-only video share** | Infuse can play and download, never change or delete. It can't reach files outside the videos folder |
| **Shared folder limited** | The Finder shared folder only answers home-network and Tailscale devices |
| **Automatic security updates** | Ubuntu installs security fixes daily. If one needs a restart, it happens at 4:30 am |
| **Nightly backup** | Your playlists, favourites, play counts, profiles and watch progress are copied every night. The last 14 are kept, on the laptop and (if you use one) on the external drive |

To see the firewall rules at any time:

```bash
sudo ufw status
```

## Steps that need you

### 1. Turn on two-step sign-in for your Tailscale account (5 minutes)

Whoever controls your Tailscale account can reach your server. You signed in to
Tailscale with Apple or Google, so turn on two-step verification **for that
account** if it isn't already on:
- **Apple:** iPhone Settings → your name → **Sign-In & Security** → Two-Factor Authentication
- **Google:** <https://myaccount.google.com/security> → **2-Step Verification**

### 2. Use HTTPS for remote access (10 minutes)

Over Tailscale your connection is already encrypted. Turning on HTTPS adds a
proper certificate, which the homemedia web app will need for iPhone
notifications.

1. Open the Tailscale admin page: <https://login.tailscale.com/admin/dns>
   - Make sure **MagicDNS** is on.
   - Under **HTTPS Certificates**, click **Enable HTTPS**.
2. On the server (connect with `ssh` from your Mac as in the setup guide):

   ```bash
   sudo tailscale serve --bg 4533
   ```

   It prints an address like `https://homemedia.tail1234.ts.net`. That's your
   new secure address.
3. Use it in your apps:
   - **Amperfy:** Server URL `https://homemedia.tail1234.ts.net` (your address)
   - **Infuse (WebDAV):** Address `homemedia.tail1234.ts.net`, Port `443`,
     **HTTPS on**, Path `/dav`

It keeps working after restarts. To turn it off: `sudo tailscale serve --https=443 off`.

### 3. Log in to the server with a key instead of a password (10 minutes)

This stops anyone on your Wi-Fi from guessing the server's login password.

1. **On your Mac**, in Terminal, create a key (press Enter at each question):

   ```bash
   ssh-keygen -t ed25519
   ```

2. Copy it to the server (use your laptop username; it asks for your password
   one last time):

   ```bash
   ssh-copy-id YOUR-USERNAME@homemedia.local
   ```

3. Check it works: this should log you in **without** asking for a password.

   ```bash
   ssh YOUR-USERNAME@homemedia.local
   ```

4. Now, **on the server** (you're logged in from step 3), turn off password logins:

   ```bash
   echo "PasswordAuthentication no" | sudo tee /etc/ssh/sshd_config.d/10-homemedia.conf
   ```

   ```bash
   sudo systemctl reload ssh
   ```

5. **Before closing this window,** open a new Terminal window and run step 3
   again. If it logs you in, you're done.

If you ever lose your Mac, you can still log in at the laptop itself with its
keyboard and screen.

### 4. When family members join

Family members install Tailscale on their phones and you invite them
(admin page → **Users** → **Invite users**). To make sure they can only reach
homemedia and nothing else on your network:

1. Open <https://login.tailscale.com/admin/acls> and replace the policy with:

   ```json
   {
     "tagOwners": { "tag:homemedia": ["autogroup:admin"] },
     "acls": [
       { "action": "accept", "src": ["autogroup:admin"], "dst": ["*:*"] },
       { "action": "accept", "src": ["autogroup:member"], "dst": ["tag:homemedia:443,4533"] }
     ]
   }
   ```

2. Go to **Machines** → the `homemedia` laptop → **⋯** → **Edit ACL tags** →
   add `tag:homemedia`.

You (the admin) keep full access. Everyone else can only use homemedia. Tagging the server also turns off Tailscale's key expiry for it, so it never
gets logged out.

## Forgot the app password?

On the server (replace the name with the one on your profile):

```bash
sudo -u homemedia env HOMEMEDIA_CONFIG=/etc/homemedia/config.toml /opt/homemedia/venv/bin/python -m homemedia.profiles reset-password "You"
```

It asks for a new password. To see the profile names, use `list` instead of
`reset-password "You"`. `set-household-pin` changes the household PIN.

## Restore a backup

Backups are in `/var/lib/homemedia/backups`, one per night, named by date.

```bash
sudo ls /var/lib/homemedia/backups
```

To go back to one (replace the date with the one you want):

```bash
sudo systemctl stop homemedia
```

```bash
sudo cp /var/lib/homemedia/backups/homemedia-20261202-033012.db /var/lib/homemedia/homemedia.db
```

```bash
sudo rm -f /var/lib/homemedia/homemedia.db-wal /var/lib/homemedia/homemedia.db-shm
```

```bash
sudo chown homemedia:homemedia /var/lib/homemedia/homemedia.db
```

```bash
sudo systemctl start homemedia
```

To make a backup right now:

```bash
sudo systemctl start homemedia-backup
```

If you set up an external drive, each backup is also copied to
`/mnt/homemedia-drive/homemedia-backups`, so one failed drive can't lose
everything. If the drive is unplugged at backup time, the copy is skipped and
the laptop copy is still made.

## Choices we made on purpose

- **No disk encryption on the server.** An encrypted disk needs a password at
  every startup, so after a power cut the server would wait until someone typed
  it in. Nothing sensitive lives on the server besides your media.
- **No VLAN.** The server firewall and Tailscale access rules give most of the
  benefit without extra hardware. If you get your own router later, put smart
  TVs, cameras and other smart-home devices on their own network first.
- **The music password is stored readable by the server.** The music app
  standard Amperfy uses requires it. The settings file is only readable by the
  server and administrators. The homemedia app's own logins (profiles) are
  separate and are stored as hashes.
