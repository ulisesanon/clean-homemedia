# Installing the media server on your Mac

This guide gets the media server running on your Mac: the database, the
backend and the web page. You don't need to know how to code. Every command
is copy and paste.

**Time:** about 20 minutes, most of it waiting for downloads.

**You need:**
- A Mac with Apple silicon (M1 or newer) and about **10 GB of free disk space**.
- An internet connection.
- Your GitHub account (the repository is private).

When it's running you can browse your library, play videos (with resume),
watch Live TV, use Pick for Me and start a Watch Party; see the
[README](../README.md) for the full list.

---

## Step 1: Install OrbStack

OrbStack runs the server's containers (small self-contained Linux systems) on
your Mac. It's free for personal use and also installs the `docker` command.

1. Download it from <https://orbstack.dev/download> and open the `.dmg`.
2. Drag **OrbStack** into **Applications**, then open it.
3. When it asks, choose **Docker** and let it finish setting up.
4. Check it works. Open **Terminal** (press ⌘ Space, type *Terminal*, press
   Return) and run:

   ```bash
   docker compose version
   ```

   You should see a line like `Docker Compose version v2.x.x`.

OrbStack must be running (its icon in the menu bar) whenever you use the server.

## Step 2: Get the code

1. Download **GitHub Desktop** from <https://desktop.github.com> and sign in
   with your GitHub account.
2. Choose **File → Clone Repository**, pick **clean-homemedia**, and click
   **Clone**. It goes into `Documents/GitHub/clean-homemedia` unless you
   choose another folder.
3. In Terminal, go into that folder:

   ```bash
   cd ~/Documents/GitHub/clean-homemedia
   ```

   Every command from here on is run from this folder.

## Step 3: Add a test video (optional)

Drag a short `.mp4` or `.mkv` file into the `test-media` folder. A clip of a
few seconds is plenty. The server can only read this folder, never change it,
and videos in it are never uploaded to GitHub. See `test-media/README.md` for
a command that makes a 2-second test clip.

## Step 4: Start the server

```bash
docker compose up --build
```

The **first time takes several minutes**: it downloads Fedora Linux, FFmpeg,
PostgreSQL and the web page's parts. Later starts take seconds.

Terminal keeps showing messages while the server runs. It's ready when you see
`Ready in` from `frontend-1` and `GET /health ... 200 OK` lines from `backend-1`.

## Step 5: Check it works

1. Open <http://localhost:8000/health> in your browser. You should see:

   ```
   {"status":"ok","transcode_hw_accel":"none","media_dir":"/media"}
   ```

2. Open <http://localhost:3000>. The first time, it asks you to **create the
   first account**: that's you, the administrator. It also asks for a
   **setup code**, which only appears in the server's log (so no one else on
   your network can create this account first). Find it with:

   ```bash
   docker compose logs backend | grep "setup code"
   ```

   (Later, add the rest of the household under **People**.)
3. Your videos appear by themselves. There's no Scan button: the server
   notices new files in the media folder within seconds (and checks the
   whole folder again every few minutes). To add your test video, copy it
   into `test-media` (or your own media folder); to make the server check
   everything again right away, run `docker compose restart backend`. Then
   open the **Movies** tab (the film-strip icon in the bar at the top; its
   name shows when you point at it): your video is there. If you added
   nothing to `test-media`, the page says there are no videos yet and shows
   sample posters, which are only pictures.
4. Open a video and press **Play**. The player picks the mode by itself:
   **Direct stream** (the original file) when your browser can play it,
   otherwise **HLS (converted)**, where the server turns it into a format
   every browser plays. HLS starts within a few seconds and converts the
   rest while you watch (for most videos it's only repackaged, which takes
   seconds even for a whole film); after that it's kept for next time. You
   can still switch between the two by hand.
5. Watch for a bit, then pause and reload the page. The video's card shows a
   progress bar, it's in **Continue Watching**, and its details say
   **Resume from …**; play it again and it picks up where
   you stopped. Videos watched to the end are marked **Watched** and start
   from the beginning next time.

**Already ran an earlier version?** Run `docker compose up --build --force-recreate`.
The web page installs any new parts by itself when it starts (`--force-recreate`
makes sure it restarts even if it was already running).

If any of these doesn't work, see [troubleshooting.md](troubleshooting.md).

## Everyday use

**Stop the server:** press **Ctrl C** in the Terminal window that's running
it. Or, from another Terminal window in the same folder:

```bash
docker compose down
```

**Start it again later** (OrbStack must be running):

```bash
docker compose up
```

**Run it in the background**, so you can close Terminal:

```bash
docker compose up -d
```

**Get the latest changes:** in GitHub Desktop click **Fetch origin**, then
**Pull origin**. Then rebuild and start:

```bash
docker compose up --build --force-recreate
```

**Use your real video library** instead of `test-media` (replace the path
with your own folder, for example an external drive):

```bash
MEDIA_HOST_PATH=/Volumes/Media docker compose up
```

**Live TV (optional):** add your channel playlist and programme guide
addresses to the `.env` file, then restart. The steps are in
[livetv/README.md](../livetv/README.md).

## Good to know

- **Your data survives restarts.** The database is kept in a Docker storage
  area, so stopping and starting doesn't lose anything.
- ⚠️ **`docker compose down -v` erases the database.** The `-v` deletes the
  stored data too. Only use it if you want to start over from empty.
- **The database password** is a placeholder (`changeme_local_dev`), fine
  while the server only runs on your Mac. To set your own, create a file
  named `.env` in this folder containing `POSTGRES_PASSWORD=your-password`
  *before the first start*.
- **Ports used:** 3000 (web page), 8000 (backend) and 5432 (database). If
  another program already uses one, see [troubleshooting.md](troubleshooting.md).
