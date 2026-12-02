# Radarr and Sonarr (optional add-on)

**Radarr** (movies) and **Sonarr** (TV) can be used as **library managers for
media you already own**. You add a rip; they identify it, rename it with a
consistent scheme (including its IMDb ID), move it into your library, fetch
its details and keep track of your collection, including which episodes of a
show you don't have yet. homemedia then picks the files up automatically.

**What this add-on does not include:** Prowlarr, indexers or download clients.
Those exist to fetch files from torrent and Usenet sites, which isn't needed
for media you own, so they're not installed or configured.

## Install

On the server (connect with `ssh` from your Mac as in the setup guide), after
homemedia itself is installed:

```bash
cd ~/homemedia && git pull && sudo ./install-arr.sh
```

It asks which of the two to install, then:
- downloads Radarr and/or Sonarr from their official sites and runs them in
  the background, starting automatically,
- creates an **inbox** folder next to your videos folder (`inbox/movies`,
  `inbox/tv`; it's in the shared folder) for new rips,
- sets up a shared "media" group so Radarr, Sonarr, homemedia and you can all
  work on the same files,
- opens their pages to your home network and Tailscale only (ports 7878 and
  8989).

## First-time setup: Radarr (about 5 minutes)

Open <http://homemedia.local:7878> on your Mac.

1. **Set a login.** It asks straight away. Choose **Forms (Login Page)**,
   **Enabled**, and a username and password.
2. **Settings → Media Management.** Click **Show Advanced** at the top, then:
   - turn on **Rename Movies**
   - **Standard Movie Format:**
     ```
     {Movie CleanTitle} ({Release Year}) {imdb-{ImdbId}} {edition-{Edition Tags}}
     ```
   - **Movie Folder Format:**
     ```
     {Movie CleanTitle} ({Release Year}) {imdb-{ImdbId}}
     ```
   - turn on **Import Extra Files** and enter `srt,ass,ssa,sub,idx,vtt` so
     subtitles come along
   - under **Root Folders**, click **Add Root Folder** and choose the
     **Movies folder inside your videos folder**. The installer prints the
     exact path at the end (normally `/srv/media/videos/Movies`)
   - **Save Changes**
3. Leave **Indexers** and **Download Clients** empty. Radarr will show
   warnings that there are none. **That's expected; ignore them.**

## First-time setup: Sonarr (about 5 minutes)

Open <http://homemedia.local:8989>.

1. **Set a login** the same way.
2. **Settings → Media Management**, **Show Advanced**:
   - turn on **Rename Episodes**
   - **Standard Episode Format:**
     ```
     {Series TitleYear} - S{season:00}E{episode:00} - {Episode CleanTitle}
     ```
   - **Daily Episode Format:**
     ```
     {Series TitleYear} - {Air-Date} - {Episode CleanTitle}
     ```
   - **Anime Episode Format:**
     ```
     {Series TitleYear} - S{season:00}E{episode:00} - {Episode CleanTitle}
     ```
   - **Series Folder Format:**
     ```
     {Series TitleYear} {imdb-{ImdbId}}
     ```
   - **Season Folder Format:** `Season {season:00}`
   - turn on **Import Extra Files**: `srt,ass,ssa,sub,idx,vtt`
   - **Root Folders → Add Root Folder:** the **TV Shows folder inside your
     videos folder** (the installer prints it; normally
     `/srv/media/videos/TV Shows`)
   - **Save Changes**
3. Ignore the "no indexers / no download client" warnings.

These names follow the TRaSH Guides scheme and match what homemedia expects,
so posters and matching work, and the IMDb ID in each name lets homemedia match
files to requests exactly.

## Bring in the collection you already have

**Radarr:** **Movies → Library Import** → choose the Movies folder inside your
videos folder →
check the matches (fix any it got wrong) → set **Monitor** to **None** →
**Import**. Then **Movies → Select All → Organize** renames everything to the
new scheme.

**Sonarr:** **Series → Library Import** → the TV Shows folder inside your
videos folder, same steps.

## Adding new rips

1. In Finder, copy the file into the shared folder's **inbox** (`movies` or
   `tv`).
2. In Radarr, if the movie isn't in your library yet: **Movies → Add New** →
   search for it → set **Monitor** to **None** → **Add Movie**. (Leave "Start
   search" unticked; there's nothing to search.)
   In Sonarr, add a new show the same way (**Series → Add New**, **Monitor:
   None**).
3. Open **Manual Import**:
   - **Radarr:** go to **Movies** (your library); **Manual Import** is a
     button in the toolbar at the top of the page.
   - **Sonarr:** go to **Wanted → Missing**; **Manual Import** is at the top
     of the page.

   Menus move a little between versions. If you can't see it there, look for
   a **Manual Import** button on the **Movies**/**Series** page or under
   **Wanted**. (The little person icon on **Activity → Queue** is only for
   downloads, so it isn't the one to use here.)

   Choose the inbox folder the installer printed (normally
   `/srv/media/inbox/movies` or `/srv/media/inbox/tv`) → **Interactive
   Import** → check each file is matched to the right title → choose **Move**
   (bottom left) → **Import**.
4. The file is renamed and moved into your library. homemedia shows it within
   15 minutes, or click **Scan for new music & videos** on the status page.

## Ripping discs you own

- **Music CDs:** XLD (Mac) or Exact Audio Copy (Windows) give perfect,
  lossless copies, ready for the **music** folder.
- **DVDs and Blu-rays:** tools like MakeMKV copy discs to files. Many discs
  have copy protection, and in some countries (including the US) getting
  around it is restricted by law, even for discs you own. Check the rules
  where you live.

## Everyday stuff

- **Updates:** each app updates itself: **System → Updates**.
- **Backups:** each app makes its own weekly backup of its settings and
  database (`/var/lib/radarr/Backups`, `/var/lib/sonarr/Backups`).
- **Something won't import with a "permission denied" error:** run
  `sudo ./install-arr.sh` again; it fixes folder permissions.
- **Remove them:**

  ```bash
  sudo systemctl disable --now radarr sonarr
  ```

  Your media stays exactly where it is.
