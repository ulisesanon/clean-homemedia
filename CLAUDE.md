# Custom Media Server

## Audience & Communication
- The builder is not a programmer. Explain changes, trade-offs, and errors in plain English without jargon unless defined.
- Keep responses concise and focused on the current task.

## Environment & Non-Obvious Constraints
- **Current Dev Host:** MacBook Pro M5 (48 GB RAM) running containers via OrbStack / Docker CLI on `arm64` using `fedora:45` base images where Linux containers are built.
- **Backend Image:** `fedora:45` + `rpmfusion-free-release-45`, then a single `dnf -y --refresh swap --allowerasing ffmpeg-free ffmpeg` for full FFmpeg. Media is mounted read-only at `/media:ro`.
- **No GPU Passthrough on macOS:** Do not mount `/dev/dri` or rely on macOS VideoToolbox inside Linux containers on the Mac. Default `TRANSCODE_HW_ACCEL=none` locally; support `vaapi` and `nvenc` for Linux hosts.
- **Future Deployment & Network:** Target is a self-hosted Linux container host over Starlink (CGNAT, variable upload bandwidth). Design streams with HLS/range support, bounded transcode caches, and clean process teardown.
- **Local-First & Zero Subscriptions:** Prefer free, open-source, self-hosted tools. Cache fetched metadata and artwork locally in PostgreSQL and `/config`. Keep paid or third-party tools (such as Infuse on Apple devices) optional.

## Build Order (Vertical Slices Only)
Finish each slice and verify it works before starting the next:
1. **Slice 1 (Current):** Container setup + PostgreSQL + minimal custom indexer (`ffprobe` + catalog) + minimal custom streamer (HTTP range `206` + FFmpeg HLS) + basic web player with watch progress.
2. **Slice 2:** Sonarr API/webhook integration + Live TV (M3U playlists and XMLTV guides).
3. **Slice 3:** "Pick for Me" (filter by media type, genres, rating, watched/unwatched + randomizer) and "Comfort Watch" (recommendations from current/rewatched titles and affinity).
4. **Slice 4:** Watch Party rooms (play/pause/seek sync + drift correction + chat, structured for future WebRTC video chat).
5. **Slice 5:** iOS/Android expansion and Infuse integration/handoff support on Apple devices.

## Verification & Scope Rules
- Do not add unrequested features, abstractions, or later-slice code early.
- Before finishing a coding task, run relevant tests, linters, or container/build checks and report pass/fail results.
- Note: `CLAUDE.md` is advisory context; for rules that must never be bypassed, use Claude Code hooks or permission rules.

## Implementation Notes (non-obvious decisions; keep unless deliberately changing)
- **Streaming generators must be `async`** (`backend/app/streamer.py: iter_file`). Starlette can't stop a plain `def` generator when a viewer disconnects, so every seek leaked an open file (measured: 5 cut-off downloads = 5 open files).
- **Range handling follows RFC 9110 §14.2:** unknown units and multi-range requests are ignored (200, whole file), malformed `bytes=` values get 416, and empty files ignore Range.
- **Scanner safety:** a scan that finds no videos, or can't open a folder, removes nothing from the catalog (an unplugged drive must not wipe it or the watch progress).
- **HLS:** at most 2 conversions at once; libx264 uses `-sc_threshold 0` plus forced keyframes every 4 s for even segments; a conversion goes live only after FFmpeg succeeds (temp folder, then rename).
- **HLS versions:** each conversion lives in `<cache>/<id>/<version>/` with its own URLs (`/api/stream/{id}/hls/{version}/...`); `current.json` (replaced atomically) says which is current; `/hls/index.m3u8` 307-redirects to it. A replaced version is kept 6 h (`KEEP_OLD_VERSIONS_SECONDS`) so viewers mid-playback aren't broken. Never delete or overwrite a version folder in place (from a Greptile review).
- **HLS requests never wait on a conversion:** a cached result is returned without the lock; if the video is already converting, `prepare_hls` answers 409 at once and the player re-asks every 3 s. Waiting on the per-video lock used to hold a worker thread per request, and ~40 waiters froze the backend (measured: `/health` silent for 10 s). Don't reintroduce a blocking wait there.
- **Cache size limit:** `TRANSCODE_CACHE_MAX_GB` (default 50); after each conversion the least recently used videos' folders (`last_used` marker) are removed until under the limit, skipping the video just converted, videos used in the last 6 h, and videos being converted. Recent use is re-checked under each video's lock just before deleting, and cached requests mark a video used under that same lock (so a video can't be handed out and deleted at once); only one size check runs at a time (`_cache_limit_guard`), and folders that vanish mid-count are skipped (all from Greptile; covered by race tests).
- **Progress save ordering (server-issued numbers):** each page load gets a session number from `POST /api/progress/session` (Postgres sequence `playback_session_numbers`, always increasing) and numbers its saves (`save_seq` via `nextSaveSeq()`). A save applies only if `(session_number, save_seq)` is greater than the stored pair: newer page wins, and within a page a higher save number wins (late saves ignored; seeking back still works). No numbers (curl) always applies, so the browser never sends an unnumbered save: a normal save waits for the session number (and fails visibly if it can't get one), and a tab-closing save with no number yet is skipped (Greptile). Decided under a `SELECT … FOR UPDATE` row lock. Two earlier designs failed Greptile review: the player's clock (broke when a clock was set back or across devices), then "an unseen session is new" (an old page's late first save took over). Don't go back to either. Side effect: an older tab's saves are ignored until it's reloaded. (`session_id`, `superseded_sessions` and `client_time_ms` may exist as unused columns in test databases.) New columns on existing tables are added by `_add_missing_columns()` in `db.py`; switch to Alembic once schema changes get more complex.
- **Player:** hls.js is tried before native HLS; one `recoverMediaError()` per 5 s for fatal media errors. Progress saves every 10 s and on pause/ended/switch, plus a `keepalive` save on `visibilitychange` (hidden) and `pagehide`. Never use `unload`/`beforeunload`. Late-finishing saves compare against the *currently* selected video (`currentId` ref), waiting saves are queued one per video, a Direct↔HLS switch captures the position synchronously, and every load clears the HLS "Converting" overlay (all from a Greptile review, each covered by a delayed-request browser test).
- **Backend details from the same review:** `prepare_hls` releases its DB connection before waiting/converting; FFmpeg maps `0:V:0` (skips cover art); range numbers over 18 digits are treated as "bigger than the file"; the DB password is passed as `PGPASSWORD`, not inside `DATABASE_URL`, so special characters work.
- **Security (no login yet):** `TrustedHostMiddleware` only answers `localhost`/`127.0.0.1` (blocks DNS rebinding; extend via `ALLOWED_HOSTS`), and `RejectOtherWebsites` refuses POST/PUT whose `Origin` isn't the frontend (CORS alone doesn't stop drive-by requests) and any request labelled `Sec-Fetch-Site: cross-site` unless its Origin/Referer is the frontend (stops other sites embedding `<video src=…>` to play videos or fingerprint the library; requests without the label, like curl or Infuse, are allowed). Both found by a Greptile security review; keep them until real authentication exists. Also from that review: the backend runs as non-root user `app` (UID 1000, `USER 1000`) with `./backend` mounted `:ro`, and ffprobe/FFmpeg get `-protocol_whitelist file`.
- **Errors:** unexpected errors become a readable 500 with CORS headers (`CatchUnexpectedErrors` in `main.py`); 422 replies never echo the bad value (NaN can't be written as JSON).

# Working With Claude Code & Cursor

## Tool Roles
- **Claude Code:** Multi-file builds, Docker/OrbStack setup, database schemas/migrations, backend/indexer/streamer/WebSocket code, and running tests or build checks.
- **Cursor:** Browsing files and folders, viewing the app in the browser, and making targeted visual or layout adjustments.

## Daily Loop
1. **One Slice at a Time:** Ask for one clear piece or vertical slice per task.
2. **State What "Done" Looks Like:** Name the files or behavior to change and the check that proves it works (for example, a test command, API response, or UI state).
3. **Reset Between Unrelated Tasks:** Use `/clear` when switching to an unrelated task or after repeated failed fixes so stale context does not carry over.
4. **Report Exact Errors:** Paste full error messages or logs when something fails instead of saying it is broken.

## Git Checkpoints
- After each working slice or feature, ask Claude Code to stage and commit changes with a clear message.
- If a later change breaks the app and is hard to fix cleanly, revert to the last working commit rather than stacking workarounds.
