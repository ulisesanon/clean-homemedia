# Troubleshooting Reference (Docker, Fedora 45, FastAPI & Next.js, Live TV, Watch Party)

Use this guide when something fails to build, start, or connect, on a Mac (OrbStack), Windows (Docker Desktop + WSL 2) or Linux. Each install guide also has a short troubleshooting table for its system: [Windows](install-windows.md#troubleshooting-on-windows), [Linux](install-linux.md#troubleshooting-on-linux), [Mac](install-mac.md). Commands below are run in the `clean-homemedia` folder (on Windows, in the Ubuntu window).

---

## 1. Known Issues & How They Were Fixed

### Fedora 45 & RPM Fusion (`ffmpeg` / `ffprobe`)
- **Issue:** Fedora 45's default `ffmpeg-free` package lacks broader codecs/containers. Running a duplicate `dnf install ffmpeg` after `dnf swap --allowerasing ffmpeg-free ffmpeg` is redundant, and new Fedora releases can occasionally hit transient mirror or repo sync delays.
- **Fix Applied:** Use `dnf -y --refresh upgrade`, install build/runtime packages (`python3`, `python3-pip`, `gcc`, `libpq-devel`, `curl`) plus the Fedora 45 RPM Fusion free repo, and run a single `dnf -y --refresh swap --allowerasing ffmpeg-free ffmpeg`.
- **What to Check If It Fails:** Inspect the `dnf` output for mirror or repository sync errors; retry with refreshed metadata or verify `ffmpeg` and `ffprobe` exist inside the container.

### Missing Python Dependencies (`requirements.txt` & `psycopg`)
- **Issue:** Copying and installing `requirements.txt` fails if the file is missing or omits the PostgreSQL driver needed by `postgresql+psycopg://`.
- **Fix Applied:** Include `backend/requirements.txt` with `fastapi`, `uvicorn[standard]`, `sqlalchemy`, `psycopg[binary]`, and `alembic`.
- **What to Check If It Fails:** Check `docker compose logs backend` for `ModuleNotFoundError` and confirm `requirements.txt` is inside `./backend`.

### Database & Backend Healthchecks (`docker-compose.yml`)
- **Issue:** Containers can be marked unhealthy or race ahead of each other if healthchecks don't match environment variables or allow startup time.
- **Fix Applied:**
  - `db` uses `pg_isready -U $${POSTGRES_USER} -d $${POSTGRES_DB}` with `start_period: 15s`.
  - `backend` uses `curl -fsS http://localhost:8000/health || exit 1` with `start_period: 20s` and waits for `db` to be `service_healthy`.
- **What to Check If It Fails:** Run `docker compose ps` and `docker compose logs db backend` to see which service failed its healthcheck and why.

### Frontend Container Startup & Dependencies
- **Issue:** Running `npm install` on every restart slows startup, but never running it again keeps old packages after an update.
- **Fix Applied:** The `frontend` command runs `npm install` only when `package.json` or `package-lock.json` changed since the last install (it keeps a fingerprint in `node_modules/.installed-from`), then starts the page (`FRONTEND_MODE=production` builds it first; the default is the development server).
- **What to Check If It Fails:** Run `docker compose logs frontend` to see if `package.json` is missing or if dependency installation hit a network/lockfile error.

### Browser CORS (`localhost:3000` -> `localhost:8000`)
- **Issue:** Even inside Docker Compose, the browser loads the UI from port `3000` and calls the API on port `8000`, which can trigger CORS errors if origins aren't allowed.
- **Fix Applied:** Configure FastAPI `CORSMiddleware` explicitly for local development origins (`http://localhost:3000` and `http://127.0.0.1:3000`).
- **What to Check If It Fails:** Open browser DevTools (Console/Network tab) on `http://localhost:3000` and look for CORS or `Failed to fetch` messages against `http://localhost:8000/health`.

### Next.js App Router & TypeScript Config
- **Issue:** Hand-created App Router starters can fail type-checking or route generation if root layout files or generated type paths are missing.
- **Fix Applied:** Ensure `src/app/layout.tsx`, `src/app/page.tsx`, `package.json`, `next.config.*`, and `tsconfig.json` are present, with `next-env.d.ts` and `.next/types/**/*.ts` included in `tsconfig.json`.
- **What to Check If It Fails:** Check `docker compose logs frontend` for missing `layout.tsx` or TypeScript errors.

### Git Hygiene & Test Media
- **Issue:** Large sample videos or generated build/cache directories can clutter git history.
- **Fix Applied:** Ignore `test-media/*` (while keeping `test-media/README.md`), `.next/`, `node_modules/`, `next-env.d.ts`, and Python cache files in `.gitignore`.

### Backend Crashes on Start / Frontend Never Starts
- **Issue:** The backend container starts `uvicorn app.main:app`. If `backend/app/main.py` is missing or has an error, the backend exits, its health check never passes, and the `frontend` (which waits for a healthy backend) never starts.
- **Fix Applied:** `backend/app/__init__.py` and `backend/app/main.py` exist, with a fast `GET /health` that never touches the database or media files.
- **What to Check If It Fails:** `docker compose logs backend` shows the Python error. `docker compose ps` shows the frontend stuck as "Created" while it waits.

### "Invalid host header" (400) or "Requests from other websites aren't allowed" (403)
- **Why:** besides sign-in, the backend protects itself two ways: it only answers requests addressed to `localhost` or `127.0.0.1` (this blocks a trick called DNS rebinding, where a malicious website could read your library), and it refuses requests made by any website other than the media server's own page at `http://localhost:3000` or `http://127.0.0.1:3000`: changes (convert, save progress, sign in), and also videos embedded in another site's page (which could otherwise play your videos and reveal what's in your library). Apps and tools that aren't web pages (curl, later Infuse) aren't affected.
- **What to Do:** open the web page at `http://localhost:3000` (not another address). If you later reach the backend by another name, add it to the `ALLOWED_HOSTS` environment variable (comma-separated, for example `localhost,127.0.0.1,mediaserver.local`). Plain `curl` commands keep working.

### "The transcode cache folder isn't writable" / Permission Denied
- **Why:** for safety, the backend runs as a normal user (`app`, user ID 1000), not as root, and its code folder is mounted read-only. A transcode cache created by an older version (which ran as root, or as user ID 10001) belongs to that other user, so HLS conversion can't write to it.
- **What to Do:** run `docker compose down`, then `docker volume rm clean-homemedia_transcode_cache`, then `docker compose up --build`. Only converted HLS copies are deleted; your videos, catalog and watch progress are untouched.
- **Videos not found on a Linux server:** the `app` user must be able to read your media files. They usually are (readable by everyone); if not, make them readable with `chmod -R a+rX /path/to/videos`.

### Database Won't Start: "unused mount/volume" (PostgreSQL 19)
- PostgreSQL 18 and newer refuse a volume mounted at `/var/lib/postgresql/data`; the Compose file now mounts `/var/lib/postgresql`, and a new install just works.
- **A database made before the change (PostgreSQL 17)** isn't upgraded automatically, and the new version **refuses to start** on it (the log says there "appears to be PostgreSQL data in /var/lib/postgresql"). Your old data is still there. To move it to the new version (tested with a 17 database restored into 19):
  1. **Find your database volume** and keep its name in `VOL` for the next commands (run them all in the same terminal, in the `clean-homemedia` folder):

     ```bash
     docker compose down
     docker volume ls --filter label=com.docker.compose.volume=pgdata --filter "label=com.docker.compose.project=$(basename "$PWD")"
     VOL=clean-homemedia_pgdata   # the name the line above printed
     ```

     (If you set `COMPOSE_PROJECT_NAME`, use that instead of the folder name.)
  2. **Make a backup with the old version.** Start it on its own for a moment, cut off from the network, and save everything up to now (a nightly backup would miss whatever changed since it ran):

     ```bash
     DUMP=~/before-upgrade-$(date +%Y%m%d-%H%M%S).dump
     ID=$(docker run -d --name old-db --network none -v "$VOL":/var/lib/postgresql/data postgres:17-alpine) \
       && sh -c 'for i in $(seq 60); do docker exec old-db pg_isready -q -U mediauser && exit 0; sleep 2; done; exit 1' \
       && (umask 077; set -C; docker exec old-db pg_dump -U mediauser -d mediaserver -Fc > "$DUMP") \
       && docker exec -i old-db pg_restore --list < "$DUMP" > /dev/null \
       && echo "Backup OK: $DUMP"
     [ -n "$ID" ] && { docker logs --tail 5 "$ID"; docker rm -f "$ID"; }
     ```

     Go on only if it printed `Backup OK`. If it didn't, the log lines show why (if it says the name `old-db` is already in use, don't remove that container: replace `old-db` with another name, such as `old-db-2`, everywhere in the block and run it again). If the old version won't start at all, use the newest nightly backup from before the update instead (in `backups/`, or the `BACKUP_HOST_PATH` folder if `.env` sets one; copy it to your home folder with `cp -p`; if that says `Permission denied`, use `sudo cp -p` and then `sudo chown "$USER"` on the copy so it's yours and still readable only by you): anything changed after it ran won't come back. Use the user and database names your old database was created with instead of `mediauser` and `mediaserver` if you changed them (in `.env`, or in your terminal with `export POSTGRES_USER=…`).
  3. **Move the old files aside** inside the same volume, so the new version sees an empty folder. Nothing is deleted, and it's safe to run again if it gets interrupted:

     ```bash
     docker run --rm -v "$VOL":/v alpine sh -c 'mkdir -p /v/old-postgres-17 && find /v -mindepth 1 -maxdepth 1 ! -name old-postgres-17 -exec mv {} /v/old-postgres-17/ \;'
     ```

  4. **Start only the database** (`docker compose up -d --wait db`). The new version makes a fresh, empty database. Don't start the rest yet: the backend would create empty tables that get in the restore's way.
  5. **Restore the backup into it**, following "Restore a backup" in [backups.md](backups.md) from step 4, with the file from step 2 (`$DUMP`, or your copied nightly file). Backups are plain `pg_dump` files, so they load into the newer version. That guide ends by starting everything.
  6. Once everyone's accounts and watch history are back, and nothing newer is missing, the old files can go: `docker run --rm -v "$VOL":/v alpine rm -rf /v/old-postgres-17`. Keep them until then.

### Port Already in Use (`5432`, `8000`, `3000`)
- **Issue:** If something on your Mac already uses one of these ports (for example a PostgreSQL installed with Homebrew on `5432`), Docker fails with `port is already allocated` / `address already in use`.
- **What to Check If It Fails:** Stop the other program (for example `brew services stop postgresql`), or change the middle number in `docker-compose.yml` (for example `"127.0.0.1:5433:5432"`).
- **Note:** By default the ports are bound to `127.0.0.1`, so the backend and web page are reachable only from the server computer. `BIND_ADDRESS=0.0.0.0` in `.env` (the installers' "home Wi-Fi" question) opens ports 3000 and 8000 to the home network. The database (5432) always stays on the server computer only.

### Backend Code Changes Don't Show Up
- **Issue:** The backend reads its code when it starts. Editing a file in `backend/app/` doesn't change the running server.
- **What to Do:** Run `docker compose restart backend`. If `backend/requirements.txt` or `backend/Dockerfile` changed, rebuild instead: `docker compose up --build`.

### New Frontend Packages Missing (`Module not found`)
- **Issue:** Packages are kept in a Docker volume, so they survive restarts. The frontend runs `npm install` when it starts if `frontend/package.json` or `frontend/package-lock.json` changed since the last install (for example after merging a package update), so a restart should be enough.
- **What to Do:** Run `docker compose restart frontend`. If it still says `Module not found`, run `docker compose run --rm frontend npm install`, then `docker compose restart frontend`.

### Next.js Writes `frontend/AGENTS.md`
- **Issue:** Next.js 16 creates `frontend/AGENTS.md` (notes for AI coding tools) every time `next dev` runs.
- **Fix Applied:** The file is committed, so it doesn't show up as a new change every time. It's harmless and can be left alone.

### Test Media Folder
- **Issue:** The backend sees `./test-media` as `/media` (read-only). If the folder is empty, there's nothing to index or play.
- **What to Check If It Fails:** Put a short `.mp4` or `.mkv` in `test-media/`; `test-media/README.md` has an FFmpeg command that makes a 2-second test clip. To use a real library, start with `MEDIA_HOST_PATH=/path/to/videos docker compose up`.

### A Video Doesn't Appear in the Library
- **How it works:** there's no Scan button. The backend checks the media folder by itself (library.py): at startup, a few seconds after files change, and every `LIBRARY_RESCAN_SECONDS` (default 600) as a safety net. It looks for `.mp4`, `.mkv`, `.avi`, `.mov`, `.m4v` and `.webm` files, skips files it has already read and that haven't changed, and reads new ones with `ffprobe`. Hidden files (names starting with `.`) are ignored. `GET /api/library/status` (signed in) shows the last check and its summary.
- **Windows drives, network drives (NAS):** they don't report changes, so new files appear at the next timed check (up to 10 minutes). Lower `LIBRARY_RESCAN_SECONDS` (e.g. 120) for quicker pickup.
- **A file is "skipped":** the last check's summary (`last_summary.errors` in `/api/library/status`) gives the reason, e.g. *ffprobe could not read this file* (damaged or not a video), *no video track found*, *ffprobe took longer than 15 seconds*. The backend log has it too: `docker compose logs backend | grep Library`.
- **Movie or show?** Files named like `Show Name - S01E02 - Title.mkv`, `Show.Name.S01E02.mkv`, `1x02`, or kept in `Show Name/Season 1/` folders are episodes; everything else is a movie. Names like `Movie Name (2020).mkv` give the year too.
- **Deleted or renamed videos:** your files are never touched. A video whose file disappears is hidden from the library at once but kept for 30 days (with everyone's progress), and comes back if the file returns. If a file was only renamed, for example when Sonarr or Radarr upgrade it, the new file takes over the old entry, progress included, as long as it's clearly the same video: the same show, season and episode, or the same film title and year (films without a year in the name don't match, and two copies of one film the server can see move nothing). After 30 days a missing video is removed for good. **Safety rule:** nothing is marked missing if the check finds no videos at all, or if a subfolder can't be opened (an unplugged drive must not wipe your library and watch progress). An empty folder next to folders that do have videos isn't protected, though: for example, a second drive whose folder is still there but empty. Its videos count as missing and are removed after 30 days, so reconnect the drive within that time. One more catch: if a folder can't be opened, a copy of the same film somewhere else can take over that folder's entry, so fix the folder's permissions quickly.
- **"file name has unusual characters; rename it to add it":** the name contains bytes that aren't valid text. Rename the file.
- **`LIBRARY_WATCH=false`:** turns off file watching (only the timer), e.g. if the system's limit on watched folders is reached with a very large library.

### Signing In, Profiles and the Kids' Lock
- **First start:** the page asks you to create the first account (the administrator), with a **setup code** from the server's log: `docker compose logs backend | grep "setup code"`. Only someone who can read the server's log can create this account. "Wrong setup code": the backend restarted and made a new code, so look in the log again (use the newest one).
- **Adding people:** the administrator uses **People**. Each person has their own progress, watched marks and hidden videos.
- **"Too many wrong passwords for this account":** 10 wrong passwords in 15 minutes pause sign-in to that account for 15 minutes on devices that have never signed in to it. A device that has signed in to the account before keeps working (it has its own limit of 10), so sign in there, or wait. Changing the password makes every other device "new" again.
- **Forgotten password:** an administrator resets it under **People**. If the only administrator forgot theirs, reset it in the database: ask for help with a command, it's a one-liner.
- **Kids' profiles see almost nothing:** a kid only sees titles with a known age rating at or below their level, and ratings come from TMDB. Without `TMDB_API_KEY`, nothing has a rating, so kids see nothing. Kids also can't use Live TV or request titles.
- **Command-line checks need sign-in:** sign in once and keep the cookie, then pass it with `-b`: `curl -c cookies.txt -H 'Origin: http://localhost:3000' -H 'Content-Type: application/json' -d '{"username":"you","password":"your-password"}' http://localhost:8000/api/auth/login`, then e.g. `curl -b cookies.txt 'http://localhost:8000/api/media?version=2'`.

### Posters, Details and Trailers (TMDB)
- **No posters:** set `TMDB_API_KEY` in `.env` (free from themoviedb.org: Settings → API; either the long "Read Access Token" or the short "API Key" works), then `docker compose up -d backend`. Details are fetched in the background in batches; new videos get them within a minute or so.
- **Wrong match:** matching uses the file name (and year, if present). Renaming the file to `Title (Year).ext` usually fixes it.
- **"TMDB refused the key":** the key is wrong or was copied with spaces. The backend log has `Metadata:` lines.
- **Posters come through the server:** the backend downloads each picture from TMDB once and keeps it (posters are fetched right after details), so the browser never contacts TMDB and browsing works without internet. If the server can't reach TMDB, pictures it hasn't kept yet show the coloured placeholders instead.

### Search and "Request title"
- **No "Not in your library" results:** searching for titles you don't have needs `TMDB_API_KEY`.
- **"Requested (waiting for a download app)":** Radarr/Sonarr aren't connected. Set `RADARR_URL`, `RADARR_API_KEY` (movies) and `SONARR_URL`, `SONARR_API_KEY` (shows) in `.env` and restart the backend; request the title again to send it.
- **"Couldn't reach Radarr…" / "refused the API key":** check the address (from inside Docker, an app on the same computer is `http://host.docker.internal:7878`, not `localhost`) and the key (Settings → General in the app).
- **Downloaded but never "available":** the download app must save into the same folder the server reads (`MEDIA_HOST_PATH`). Once the file is in the library and matched on TMDB, the request turns "available".

### Player Extras
- **Subtitles:** the list shows tracks inside the file and `.srt`/`.vtt` files next to the video with the same name (`Movie.srt`, `Movie.en.srt`). Picture-based subtitles (Blu-ray PGS, DVD) can't be shown in a browser and aren't listed.
- **Audio language:** choosing a track other than the first switches to the converted copy (browsers can't switch audio tracks in the original file). The first time for each choice, it starts within seconds and converts while you watch.
- **Quality:** for slow connections, pick 720p or 480p (in converted mode). Each quality is converted once and kept.
- **Skip intro:** appears when the file has a chapter named like "Intro", "Opening" or "Recap". Files without chapters don't get it.
- **Next episode:** at the end of an episode, the next one starts after a 10-second countdown (Cancel stops it).
- **AirPlay:** Safari shows its AirPlay button on the video. The Apple TV must be able to reach the server's address (see "Other devices" below).

### Other Devices at Home (Phones, Tablets, TVs)
- Set `BIND_ADDRESS=0.0.0.0` and `PUBLIC_HOSTNAMES` to the address you'll type (e.g. `192.168.1.50`), restart, and open `http://192.168.1.50:3000` on the device. Use `FRONTEND_MODE=production` for speed. The installers do this when you say yes to home Wi-Fi; see [install.md](install.md).
- **"Invalid host header" (400) from another device:** its address isn't in `PUBLIC_HOSTNAMES`.
- **Page loads but says it can't reach the backend:** a firewall blocks port 8000 (Windows: allow ports 3000 and 8000 on private networks).

### Graphics Card (NVIDIA)
- The installers turn the card on by themselves when containers can use it: they put `COMPOSE_FILE=docker-compose.yml:docker-compose.nvidia.yml` in `.env`, so a plain `docker compose up -d` includes it. (Side effect: with `COMPOSE_FILE` set, Docker no longer reads a `docker-compose.override.yml` by itself. If you make one, add it to that line: `COMPOSE_FILE=docker-compose.yml:docker-compose.nvidia.yml:docker-compose.override.yml`.) If a rerun of the installer can't download its small test image (for example Docker Hub refusing for a while), it keeps the card setting from the last run; if the test runs and fails, it switches to the processor. `./install.sh --cpu` switches the card off by hand. The administrator's home page shows **Transcode: nvenc** once conversions use the card (and `none` when the processor is used). No card at all? See [no-gpu.md](no-gpu.md).
- **Windows (install-windows.ps1):** containers use the Windows NVIDIA driver; update it with the NVIDIA app, restart Docker Desktop, then in Ubuntu check `docker run --rm --gpus all -e NVIDIA_DRIVER_CAPABILITIES=compute,video,utility fedora:45 nvidia-smi -L` names the card. Then run the installer again and it switches to the card.
- **Fedora (install.sh):** check the driver with `nvidia-smi` (it should name the card), then the containers with `sudo docker run --rm --gpus all -e NVIDIA_DRIVER_CAPABILITIES=compute,video,utility fedora:45 nvidia-smi -L`. If `nvidia-smi` fails after a restart, the usual causes are Secure Boot (the key wasn't enrolled on the blue "MOK management" screen; run `sudo mokutil --import /etc/pki/akmods/certs/public_key.der`, restart and enroll it) or a card older than the driver supports. Once both commands work, run `./install.sh` again and it switches to the card.
- **Ubuntu, Debian and other Linux:** install the driver and the NVIDIA Container Toolkit yourself ([install-linux.md](install-linux.md#3-nvidia-card-on-ubuntudebian-optional)), check the same two commands, then run `./install.sh` again.
- **It says "none":** the card wasn't usable, and conversions fell back to the processor (they still work, just slower). `docker compose logs backend | grep -i "graphics card"` says why. Check the `docker run … nvidia-smi -L` command above names the card, update the NVIDIA driver, and restart the backend (`docker compose up -d --force-recreate backend`). After a driver error the server goes back to the processor for 10 minutes, then tries the card again.

### Watch Progress
- **How it works:** while a video plays, the player saves your position every ~10 seconds, and also when you pause, reach the end, or switch videos (`PUT /api/progress/{id}`). It's stored in PostgreSQL, so it survives restarts. Reaching 95% marks a video **Watched**; watched videos start from the beginning.
- **It doesn't resume:** positions in the first 5 seconds, or the last 5 seconds, aren't resumed. Check what's saved with `curl -b cookies.txt http://localhost:8000/api/progress/1` (use the video's id from `GET /api/media`, and the cookie from "Signing In").
- **"Couldn't save your place":** the backend or database isn't reachable; check `docker compose ps`. Playback continues; the next save tries again.
- **Two tabs or devices playing the same video:** the one opened (or reloaded) most recently "wins": saves from an older tab are ignored until that tab is reloaded. This is what stops a slow save from an old tab overwriting your newer position.
- **Progress disappeared:** progress belongs to a catalog entry. While a video's file is missing its progress is kept (30 days), and a renamed file keeps it when it's clearly the same video (see "Deleted or renamed videos" above). A renamed file that can't be matched, such as a film without a year in its name, counts as a new video, and the old entry's progress goes after 30 days. `docker compose down -v` erases all progress.
- **Backend log says "Database not ready yet (try N of 10)":** normal on first start; the backend waits for PostgreSQL and tries again.

### Playback Problems
- **Direct or HLS is chosen by itself:** the player asks the browser whether it can play the file as it is (MP4 with H.264 plays almost everywhere; MKV, AVI and often HEVC don't). If not, it uses HLS. If Direct was chosen but fails anyway, it switches to HLS and says so under the player ("Switched to the converted version"). If you pick a mode yourself, that's kept for the video.
- **"The browser can't play this file's format":** you chose Direct stream yourself and this browser can't play the file. Switch to **HLS (converted)**.
- **HLS start-up and speed:** HLS starts once the first few seconds are ready and converts the rest while you watch ("Converting while you watch"); until then you can only skip ahead as far as what's ready. Videos that are already H.264 (most) are just repackaged: the picture is kept as it is, so a whole film takes seconds. Others (HEVC, 10-bit, lower qualities) are really converted, using an NVIDIA card when there's one the containers can use, and the processor otherwise (always on a Mac; see [no-gpu.md](no-gpu.md)). The result is cached, so the next time is instant. Conversions longer than 2 hours are stopped.
- **"Getting to where you left off… that part is still being converted":** you're resuming at a spot that isn't converted yet. The player waits (without saving over your spot) and jumps there as soon as it's ready. If the conversion ends and your spot still can't be reached, it plays from the start and says so.
- **"FFmpeg couldn't convert this video: …":** the end of FFmpeg's own error message is shown. Usually the file is damaged. `docker compose logs backend` has more detail.
- **"Already converting 2 videos…":** at most two HLS conversions run at once, so the server stays responsive. Wait for one to finish, or use Direct stream. (A conversion keeps going even if you switch to another video, and its result is saved for next time.)
- **"Starting the conversion… (checking again every few seconds)":** the first seconds weren't ready within 8 seconds (a slow conversion). The player checks back every 3 seconds; nothing to do. Everyone who opens a video that's already converting joins that conversion instead of starting another.
- **"Something went wrong on the server. Details are in the backend logs.":** an unexpected error. Run `docker compose logs backend` and look for "Unexpected error"; paste the lines after it when asking for help. A common cause is the database not running (`docker compose ps`).
- **`Module not found: Can't resolve 'hls.js'`:** the frontend was started before the HLS player was added, so its package wasn't installed. Run `docker compose run --rm frontend npm install`, then `docker compose restart frontend`.
- **HLS cache:** converted files are kept in the `transcode_cache` Docker volume and reused. A video that changes is converted again automatically into a new "version"; anyone still watching the old one keeps watching it undisturbed, and old versions are deleted 6 hours after being replaced. The whole cache is limited to `TRANSCODE_CACHE_MAX_GB` (default 50 GB): when it's over, the least recently used videos' conversions are removed (they're converted again if needed), but never one used in the last 6 hours. To change the limit, start with for example `TRANSCODE_CACHE_MAX_GB=100 docker compose up`. To empty the cache completely, run `docker compose down` and then `docker volume rm clean-homemedia_transcode_cache` (your videos, catalog and watch progress are not affected).
- **Hardware transcoding:** NVIDIA (`nvenc`) on Windows and Linux is set up by the installers (see "Graphics Card (NVIDIA)" above). Intel/AMD (`vaapi`, Linux only) isn't usable yet: the backend image lacks the Intel/AMD video drivers and it's untested on hardware. Never on a Mac: containers there can't reach the graphics chip.

### Live TV
Setup steps are in `livetv/README.md`. The channels and guide load by themselves (when the backend starts, then every hour); if they don't appear, the reason is in `docker compose logs backend` (lines starting `Live TV`).
- **`ModuleNotFoundError: No module named 'httpx'` (backend won't start):** the backend image was built before Live TV was added. Rebuild it: `docker compose up --build`.
- **"Live TV isn't set up":** no channel playlist yet. Add it on the Live TV page (Channel playlist box, administrators only), or set `LIVE_TV_M3U_URL` in `.env` (next to `docker-compose.yml`) and restart the backend with `docker compose up -d backend`. Values in `.env` are only read when a container starts.
- **"points at a private network address" when adding a link:** links added on the page must be on the public internet. For a device at home you trust (a TV tuner), list its address in `LIVE_TV_TRUSTED_HOSTS` in `.env` and restart the backend.
- **"… local files must be inside /livetv, /media":** for safety, a playlist or guide file must be in the project's `livetv/` folder (use `/livetv/name.m3u`) or your media folder (`/media/...`). Paths elsewhere, or with `..` in them, are refused.
- **"… file not found":** use the path *inside the container*: `/livetv/my-channels.m3u`, not the path on your Mac.
- **"… timed out" / "couldn't connect" / "the server answered HTTP 404" / "took longer than 120 s to download":** the playlist or guide address didn't work (addresses in these messages hide user names, passwords and anything after `?`, as IPTV addresses often contain your account details). Open it in your browser to check it. The previous channel list or guide is kept, so nothing disappears because of a failed refresh (status "partial").
- **"A Live TV refresh is already running":** one refresh at a time (the automatic one runs at startup and every `GUIDE_REFRESH_SECONDS`, default 3600). Try again in a moment.
- **"Now" and "Next" say "No guide info":** either no guide is set (`LIVE_TV_XMLTV_URL`), or the guide's channel ids don't match the playlist. A programme matches a channel when the guide's `channel="…"` equals the playlist's `tvg-id="…"` (or, if a channel has no `tvg-id`, its name equals one of the guide's `<display-name>`s). The summary says how many programmes didn't match. Guide times are stored in UTC and shown in your own time zone.
- **Refreshing twice doesn't add copies:** a channel is recognised by its `tvg-id`, group and name together, so HD/SD versions that share a `tvg-id` are all kept, and a provider changing the token in its stream addresses doesn't create "new" channels. Each refresh replaces the guide of the channels it covers, so a programme the provider changed doesn't linger next to its replacement.
- **A channel's id changed after updating:** the way channels are recognised changed once (to keep HD/SD versions), so the first refresh after updating replaces them with new ids. Nothing to do.
- **"Couldn't reach the channel … it may be offline" (502) / "The channel didn't answer in time" (504):** the channel's own server is down, refused, or sent nothing for 15 seconds. The player shows this after at most about 15 seconds; it never hangs. (The page asks the backend why the channel failed, `GET /api/livetv/channels/{id}/last-error`, rather than connecting to the channel again, since many providers allow only one connection per account.)
- **"Ready: press play ▶ to start":** your browser didn't let the channel start with sound by itself. Press play once.
- **Backend log says "expat_… is older than 2.7.2":** the XML library the guide reader uses is out of date; rebuild the backend image (`docker compose build --pull backend`) to get the latest Fedora packages. Try again later, or check the channel works in VLC.
- **"This channel's video format can't be played in this browser":** the channel works, but sends a continuous MPEG-TS stream, which most browsers can't decode. Channels with an `.m3u8` (HLS) address play in every browser. (Converting MPEG-TS for the browser isn't built yet.)
- **HLS channel loads the playlist, then fails ("This channel stopped playing…"):** the backend relays the playlist and every piece of video (so your provider's addresses, which often contain your login, never reach the browser). Check `docker compose logs backend` for the reason; "points at a private network address" means a channel or its pieces are on a home-network address, which the relay refuses for safety when the channel list comes from a provider's web address (so a provider can't use your server to reach other devices at home). Your own local playlist file (in `livetv/`) may use home-network addresses, e.g. a tuner box. With a provider's playlist and a tuner at home, list the tuner's address in `LIVE_TV_TRUSTED_HOSTS` in `.env`.

### Watch Party
- **Start a room:** open a video's details and press **Watch Party**; share the 6-letter code. Others open the **Watch Party** tab and type it. Play, pause and seeking stay in step for everyone. There's no chat yet.
- **From the command line:** `curl -X POST -H 'Origin: http://localhost:3000' -H 'Content-Type: application/json' -d '{"media_id": 1, "display_name": "Ana"}' http://localhost:8000/api/watchparty/rooms` (use an id from `GET /api/media`). The answer has the invite code (`room_code`) and your `member` id. `GET /api/watchparty/rooms/CODE` shows the room.
- **"No video with that id in the catalog" (404):** the video isn't in the library (yet); use an id from `GET /api/media`.
- **"No watch party with that code" (404, or WebSocket closed with code 4404):** the code is mistyped (codes never contain 0, O, 1, I or L; lowercase is fine), or the room's video left the catalog: deleting a video deletes its rooms.
- **WebSocket refused with 403:** it was opened from a page other than the media server's own (`http://localhost:3000`). That's deliberate: browsers don't protect WebSockets with CORS, so the backend checks the page's address itself. Tools without an Origin header (scripts, apps) are allowed.
- **WebSocket closed with code 1009:** a message was over 64 KB (`UVICORN_WS_MAX_SIZE`); real messages are tiny.
- **"Too many messages; slow down":** more than 20 messages in 5 seconds from one connection. Players should send a seek when the user stops dragging, and a heartbeat every few seconds at most.
- **The same person listed twice:** they opened the room in two tabs (or reconnected while the old connection was still open). Each open connection is its own member; the extra one disappears when that tab closes.
- **Someone still listed after closing their tab:** a connection that vanishes without saying goodbye is noticed by the server's ping within about 40 seconds.
- **Rooms after a restart:** rooms and their playback state are saved in PostgreSQL, so they survive restarts; everyone just reconnects.
- **Only one backend process:** live connections are tracked in the backend's memory. Don't run several backend processes (e.g. uvicorn `--workers`) until a shared message channel is added.

---

## 2. Quick Verification Checklist

1. **Validate Compose Config:** `docker compose config`
2. **Check Service Status & Logs:** `docker compose ps` and `docker compose logs -f`
3. **Test Backend Health:** `curl -fsS http://localhost:8000/health` should print `{"status":"ok","transcode_hw_accel":"none","transcode_hw_accel_requested":"none","media_dir":"/media"}`
4. **Open Web UI:** Visit `http://localhost:3000`, sign in (or create the first account), and confirm the **Library** tab shows your test videos under Recently Added, without console errors. Copy a video into the media folder: it appears within seconds without pressing anything.
   For the `curl` checks below, sign in first (see "Signing In" above) and add `-b cookies.txt` to each command.
5. **Test Streaming:** `curl -sS -D - -o /dev/null -H 'Range: bytes=0-1023' http://localhost:8000/api/stream/1/direct` should show `206 Partial Content` and `Content-Range: bytes 0-1023/…` (use an id from `GET /api/media`). On the web page, click **Play**, then try **HLS (converted)**.
6. **Test Watch Progress:** play a video for a while, pause, reload the page: the card should say **Resume from …**. Or by hand: `curl -X PUT -H 'Content-Type: application/json' -d '{"position_seconds": 30}' http://localhost:8000/api/progress/1`, then `curl http://localhost:8000/api/progress/1`.
7. **Test Live TV (optional):** `curl -X POST -H 'Origin: http://localhost:3000' http://localhost:8000/api/livetv/refresh` should print a summary (`"status":"not_configured"` if Live TV isn't set up). Run it twice: `channels_count` and `guide_entries_count` stay the same. `curl http://localhost:8000/api/livetv/channels` lists the channels with `now`/`next`.
8. **Test Watch Party (optional):** create a room (see "Watch Party" above), then `curl -X POST -H 'Origin: http://localhost:3000' -H 'Content-Type: application/json' -d '{"event_type": "play", "position_seconds": 10}' http://localhost:8000/api/watchparty/rooms/CODE/state` and `GET` the room: `is_playing` is true and `state_version` went up.
9. **Save Checkpoint When Green:** Once everything works, commit your changes to git before starting the next slice.
