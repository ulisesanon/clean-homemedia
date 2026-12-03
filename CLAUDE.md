# Custom Media Server

## Audience & Communication
- The builder is not a programmer. Explain changes, trade-offs, and errors in plain English without jargon unless defined.
- Keep responses concise and focused on the current task.

## Environment & Non-Obvious Constraints
- **Current Dev Host:** MacBook Pro M5 (48 GB RAM) running containers via OrbStack / Docker CLI on `arm64` using `fedora:45` base images where Linux containers are built.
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
