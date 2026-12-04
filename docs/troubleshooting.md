# Troubleshooting Reference (Docker, Fedora 45, FastAPI & Next.js, Live TV, Watch Party)

Use this guide when something fails to build, start, or connect during Vertical Slice 1 setup on macOS (M5 MacBook Pro + OrbStack/Docker CLI) or Linux containers.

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
- **Issue:** Running `npm install` on every restart slows startup when `node_modules` already exists, or fails if `package.json` has not been created yet.
- **Fix Applied:** The `frontend` command checks for `package.json` first and only runs `npm install` when `node_modules/.bin` is missing before starting `npm run dev -- -H 0.0.0.0`.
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
- **Why:** the backend has no login yet, so it protects itself two ways: it only answers requests addressed to `localhost` or `127.0.0.1` (this blocks a trick called DNS rebinding, where a malicious website could read your library), and it refuses requests made by any website other than the media server's own page at `http://localhost:3000` or `http://127.0.0.1:3000`: changes (scan, convert, save progress), and also videos embedded in another site's page (which could otherwise play your videos and reveal what's in your library). Apps and tools that aren't web pages (curl, later Infuse) aren't affected.
- **What to Do:** open the web page at `http://localhost:3000` (not another address). If you later reach the backend by another name, add it to the `ALLOWED_HOSTS` environment variable (comma-separated, for example `localhost,127.0.0.1,mediaserver.local`). Plain `curl` commands keep working.

### "The transcode cache folder isn't writable" / Permission Denied
- **Why:** for safety, the backend runs as a normal user (`app`, user ID 1000), not as root, and its code folder is mounted read-only. A transcode cache created by an older version (which ran as root, or as user ID 10001) belongs to that other user, so HLS conversion can't write to it.
- **What to Do:** run `docker compose down`, then `docker volume rm clean-homemedia_transcode_cache`, then `docker compose up --build`. Only converted HLS copies are deleted; your videos, catalog and watch progress are untouched.
- **Videos not found on a Linux server:** the `app` user must be able to read your media files. They usually are (readable by everyone); if not, make them readable with `chmod -R a+rX /path/to/videos`.

### Port Already in Use (`5432`, `8000`, `3000`)
- **Issue:** If something on your Mac already uses one of these ports (for example a PostgreSQL installed with Homebrew on `5432`), Docker fails with `port is already allocated` / `address already in use`.
- **What to Check If It Fails:** Stop the other program (for example `brew services stop postgresql`), or change the middle number in `docker-compose.yml` (for example `"127.0.0.1:5433:5432"`).
- **Note:** The ports are bound to `127.0.0.1`, so the database, backend and web page are reachable only from your Mac, not from other devices on your network.

### Backend Code Changes Don't Show Up
- **Issue:** The backend reads its code when it starts. Editing a file in `backend/app/` doesn't change the running server.
- **What to Do:** Run `docker compose restart backend`. If `backend/requirements.txt` or `backend/Dockerfile` changed, rebuild instead: `docker compose up --build`.

### New Frontend Packages Missing (`Module not found`)
- **Issue:** The frontend only runs `npm install` the first time (when `node_modules/.bin` is missing), so packages added to `frontend/package.json` later aren't installed automatically.
- **What to Do:** Run `docker compose run --rm frontend npm install`, then `docker compose restart frontend`.

### Next.js Writes `frontend/AGENTS.md`
- **Issue:** Next.js 16 creates `frontend/AGENTS.md` (notes for AI coding tools) every time `next dev` runs.
- **Fix Applied:** The file is committed, so it doesn't show up as a new change every time. It's harmless and can be left alone.

### Test Media Folder
- **Issue:** The backend sees `./test-media` as `/media` (read-only). If the folder is empty, there's nothing to index or play.
- **What to Check If It Fails:** Put a short `.mp4` or `.mkv` in `test-media/`; `test-media/README.md` has an FFmpeg command that makes a 2-second test clip. To use a real library, start with `MEDIA_HOST_PATH=/path/to/videos docker compose up`.

### Scan Skips a File or Finds Nothing
- **How the scan works:** `POST /api/index/scan` (the **Scan Media** button) looks for `.mp4`, `.mkv`, `.avi`, `.mov`, `.m4v` and `.webm` files in the media folder, reads each with `ffprobe` (15-second limit per file), and saves one row per file in PostgreSQL. It ignores hidden files (names starting with `.`, such as macOS `._*` and `.DS_Store`) and shortcuts pointing outside the media folder.
- **A file is "skipped":** the scan result lists it under `errors` with the reason, for example *ffprobe could not read this file* (damaged or not really a video), *no video track found*, or *ffprobe took longer than 15 seconds*. The rest of the scan still finishes.
- **"files_found": 0:** the folder is empty, or the videos have another extension. Check `docker compose exec backend ls -la /media`.
- **Deleted videos:** a scan removes catalog entries for videos no longer in the folder (your files are never touched). **Safety rule:** if a scan finds no videos at all, nothing is removed and the result says the entries were kept, because an empty folder usually means a drive isn't connected. Reconnect it and scan again.
- **"file name has unusual characters; rename it to add it":** the name contains bytes that aren't valid text (it happens with files copied from old Linux or Windows drives). Rename the file and scan again.
- **"couldn't open this folder":** a subfolder couldn't be read (permissions, or a network drive dropped out). As a precaution, that scan removes nothing from the catalog. Fix access and scan again.
- **"A scan is already running":** only one scan runs at a time; wait for the first to finish.
- **Database errors on scan:** run `docker compose logs backend db`. The catalog table is created automatically when the backend starts.

### Watch Progress
- **How it works:** while a video plays, the player saves your position every ~10 seconds, and also when you pause, reach the end, or switch videos (`PUT /api/progress/{id}`). It's stored in PostgreSQL, so it survives restarts. Reaching 95% marks a video **Watched**; watched videos start from the beginning.
- **It doesn't resume:** positions in the first 5 seconds, or the last 5 seconds, aren't resumed. Check what's saved with `curl http://localhost:8000/api/progress/1` (use the video's id from `GET /api/media`).
- **"Couldn't save your place":** the backend or database isn't reachable; check `docker compose ps`. Playback continues; the next save tries again.
- **Two tabs or devices playing the same video:** the one opened (or reloaded) most recently "wins": saves from an older tab are ignored until that tab is reloaded. This is what stops a slow save from an old tab overwriting your newer position.
- **Progress disappeared:** progress belongs to a catalog entry. If a video is removed from the catalog (its file was deleted or renamed), its progress goes too. Renaming a file counts as a new video. `docker compose down -v` erases all progress.
- **Backend log says "Database not ready yet (try N of 10)":** normal on first start; the backend waits for PostgreSQL and tries again.

### Playback Problems
- **"The browser can't play this file's format":** Direct stream sends the original file, and browsers only understand some formats (MP4 with H.264 video plays almost everywhere; MKV, AVI and HEVC often don't). Switch to **HLS (converted)**.
- **HLS takes a long time to start:** the first time, FFmpeg converts the whole video before playback starts, using the processor only on a Mac (`TRANSCODE_HW_ACCEL=none`). A long movie can take many minutes. The result is cached, so the next time is instant. Conversions longer than 2 hours are stopped.
- **"FFmpeg couldn't convert this video: …":** the end of FFmpeg's own error message is shown. Usually the file is damaged. `docker compose logs backend` has more detail.
- **"Already converting 2 videos…":** at most two HLS conversions run at once, so the server stays responsive. Wait for one to finish, or use Direct stream. (A conversion keeps going even if you switch to another video, and its result is saved for next time.)
- **"Converting for HLS… (already in progress, checking again every few seconds)":** this video is already being converted (by an earlier click or another viewer). The player checks back every 3 seconds and starts playing when it's ready; nothing to do. Behind the scenes the backend answers "409, already being converted" instead of making each request wait, so many requests can't tie up the server.
- **"Something went wrong on the server. Details are in the backend logs.":** an unexpected error. Run `docker compose logs backend` and look for "Unexpected error"; paste the lines after it when asking for help. A common cause is the database not running (`docker compose ps`).
- **`Module not found: Can't resolve 'hls.js'`:** the frontend was started before the HLS player was added, so its package wasn't installed. Run `docker compose run --rm frontend npm install`, then `docker compose restart frontend`.
- **HLS cache:** converted files are kept in the `transcode_cache` Docker volume and reused. A video that changes is converted again automatically into a new "version"; anyone still watching the old one keeps watching it undisturbed, and old versions are deleted 6 hours after being replaced. The whole cache is limited to `TRANSCODE_CACHE_MAX_GB` (default 50 GB): when it's over, the least recently used videos' conversions are removed (they're converted again if needed), but never one used in the last 6 hours. To change the limit, start with for example `TRANSCODE_CACHE_MAX_GB=100 docker compose up`. To empty the cache completely, run `docker compose down` and then `docker volume rm clean-homemedia_transcode_cache` (your videos, catalog and watch progress are not affected).
- **Hardware transcoding (Linux servers only):** set `TRANSCODE_HW_ACCEL=vaapi` (Intel/AMD, needs `/dev/dri` passed into the backend container) or `nvenc` (NVIDIA, needs the NVIDIA container runtime). Never on a Mac: containers there can't reach the GPU. These two options aren't tested yet.

### Live TV
Setup steps are in `livetv/README.md`. The **Refresh Guide** summary on the page always says what went wrong; it's also in `docker compose logs backend` (lines starting `Live TV`).
- **`ModuleNotFoundError: No module named 'httpx'` (backend won't start):** the backend image was built before Live TV was added. Rebuild it: `docker compose up --build`.
- **"Live TV isn't set up":** `LIVE_TV_M3U_URL` is empty. Add it to `.env` (next to `docker-compose.yml`) and restart the backend with `docker compose up -d backend`. Values in `.env` are only read when a container starts.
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
- **HLS channel loads the playlist, then fails ("This channel stopped playing…"):** the playlist comes through the backend, but its video segments are fetched straight from your provider. If the provider doesn't allow that from a web page (CORS), the browser refuses; this needs a provider fix or a future "relay segments too" feature.

### Watch Party (backend only so far)
- **Start a room:** `curl -X POST -H 'Origin: http://localhost:3000' -H 'Content-Type: application/json' -d '{"media_id": 1, "display_name": "Ana"}' http://localhost:8000/api/watchparty/rooms` (use an id from `GET /api/media`). The answer has the invite code (`room_code`) and your `member` id. `GET /api/watchparty/rooms/CODE` shows the room.
- **"No video with that id in the catalog" (404):** scan first, then use an id from `GET /api/media`.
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
3. **Test Backend Health:** `curl -fsS http://localhost:8000/health` should print `{"status":"ok","transcode_hw_accel":"none","media_dir":"/media"}`
4. **Open Web UI:** Visit `http://localhost:3000` and confirm it shows **Backend: Reachable (ok)**, the hardware transcoding setting, and the media folder, without console errors. Click **Scan Media** and confirm your test videos are listed; a second scan should report them as "updated", not "added".
5. **Test Streaming:** `curl -sS -D - -o /dev/null -H 'Range: bytes=0-1023' http://localhost:8000/api/stream/1/direct` should show `206 Partial Content` and `Content-Range: bytes 0-1023/…` (use an id from `GET /api/media`). On the web page, click **Play**, then try **HLS (converted)**.
6. **Test Watch Progress:** play a video for a while, pause, reload the page: the card should say **Resume from …**. Or by hand: `curl -X PUT -H 'Content-Type: application/json' -d '{"position_seconds": 30}' http://localhost:8000/api/progress/1`, then `curl http://localhost:8000/api/progress/1`.
7. **Test Live TV (optional):** `curl -X POST -H 'Origin: http://localhost:3000' http://localhost:8000/api/livetv/refresh` should print a summary (`"status":"not_configured"` if Live TV isn't set up). Run it twice: `channels_count` and `guide_entries_count` stay the same. `curl http://localhost:8000/api/livetv/channels` lists the channels with `now`/`next`.
8. **Test Watch Party (optional):** create a room (see "Watch Party" above), then `curl -X POST -H 'Origin: http://localhost:3000' -H 'Content-Type: application/json' -d '{"event_type": "play", "position_seconds": 10}' http://localhost:8000/api/watchparty/rooms/CODE/state` and `GET` the room: `is_playing` is true and `state_version` went up.
9. **Save Checkpoint When Green:** Once everything works, commit your changes to git before starting the next slice.
