# homemedia plan

What's being built next, and the decisions behind it. The music server
(Subsonic API for Amperfy) and the video share for Infuse are already done;
this plan covers homemedia's **own video app**.

Design mockup (clickable iPhone prototype, browser, TV and admin screens):
<https://claude.ai/artifact/DGdzqYxef621qSVy5kMiwZ>

## The hardware it's tuned for

**One device does everything:** the Dell runs the server, stores the media
and does all video conversion. No second computer is needed for any task.

**Decided: own hardware at home, not a cloud server.** The library is under
1 TB and most watching happens at home, so the Dell is cheapest (about $2–3 a
month of electricity after a one-time storage purchase) and fastest. A cloud
server would only win with lots of remote viewing; it would also mean
uploading the whole library over Starlink.

| | Known so far | To confirm |
|---|---|---|
| Server (the only device) | Dell Latitude 7000-series running Ubuntu: 64-bit Intel Core with **Quick Sync**, 8–16 GB memory, small SSD | Exact model (sticker on the bottom), e.g. 7490 |
| Library | Under 1 TB, mostly watched at home | — |
| Video storage | **Preferred:** swap the internal SSD for a 2 TB M.2 SSD before installing Ubuntu (one box, nothing to come unplugged). **Alternative:** a USB 3 external drive | Exact SSD type for the model |
| Internet | Starlink standard plan: shared address (no port forwarding), upload usually ~5–25 Mbps | Actual evening upload speed (speedtest.net) |
| Remote access | Tailscale (required with Starlink) | — |

Update this table when the details are confirmed. Settings below that depend
on them are marked *(tune)*.

**Decided: no cloud storage or cloud backups.** Everything stays on the local
machine and the drives plugged into it. Backups get a second copy on a USB
stick (`setup-usb-backup.sh`), never online. Outside services are limited to
**Tailscale** (the connection for remote access only) and **TMDB** (looking up
details and artwork only). Alerts are shown in the app only: no phone push,
email or ntfy.

## Hardware-driven decisions

1. **Convert as little as possible.** For each new file, the server uses the
   first step that works and stops there:
   1. **Play it as it is**: MP4/MOV with H.264 or HEVC video and AAC audio.
   2. **Repackage it** (change the container, such as MKV to MP4, without
      re-encoding): seconds, no quality loss.
   3. **Convert only the audio** (add a stereo AAC track next to DTS/TrueHD).
   4. **Fully re-encode the video**: only when nothing else works, overnight.

   Most files stop at step 1 or 2, so the laptop's speed rarely matters.
2. **Use Intel Quick Sync for the conversion that remains.** ffmpeg uses the
   laptop's built-in video converter (VAAPI/QSV on Linux) instead of the main
   processor.
   - Live conversion: roughly 3–5 HD streams at once instead of about 1.
   - Full re-encodes (step 4) run much faster.
   - Fall back to normal (software) conversion automatically if the hardware
     converter isn't available, and log which one is in use.
3. **Make away-from-home versions live, not stored** *(tune)*. Lower-quality
   versions are created on the fly with Quick Sync only while someone is
   watching remotely, instead of storing extra copies of every file. That
   saves disk space and overnight time. Levels, tuned for Starlink's upload so
   1–2 remote viewers stay smooth:

   | Level | Resolution | Target bitrate | Used for |
   |---|---|---|---|
   | Original | as filed | as filed | At home, when the iPhone can play it directly |
   | High | 1080p | ~5 Mbps | Remote, good connection |
   | Medium | 720p | ~2.5 Mbps | Remote, typical Starlink evening |
   | Low | 480p | ~1 Mbps | Remote, poor connection or cellular data saver |

   The player picks the level automatically (HLS with several quality levels)
   and steps down rather than buffering. Profile setting "Quality on cellular"
   (Data saver / Automatic / Best) nudges the choice.
4. **Limit simultaneous remote streams** (admin setting, default **2**)
   *(tune)*. A third remote viewer gets a friendly "the server is busy away
   from home, try a lower quality or try again shortly" message instead of
   everyone buffering. Streams from inside the home network are never limited.
   The admin dashboard shows a "Now playing" list.
5. **External drive support in the installer.** The installer should detect a
   USB drive, mount it at the same place on every boot, and point the videos
   folder at it, so a reboot never leaves the server looking at an empty
   folder. No reformatting without an explicit yes.

## Optional: Radarr/Sonarr hook for requests (stage 4)

For owners using the Radarr/Sonarr add-on ([ARR.md](ARR.md)). When the admin
approves a request, homemedia can add the title to Radarr (movies) or Sonarr
(shows) through their local API, with **Monitor = None** and **no search**, so
it's waiting in their library. The owner rips the disc into the inbox and
imports it there; Radarr/Sonarr rename it with its IMDb ID, and homemedia
matches the new file to the request by that IMDb ID.

**homemedia never searches indexers or connects to download clients**, and
this hook doesn't either: it only adds a title to the library list. Off by
default; turned on in the admin settings with each app's address and API key.

## How the work is split

Two separate sessions, each on its own branch, merged through pull requests:

| Session | Owns | Branch |
|---|---|---|
| **Server build** | `homemedia/*.py`, `install.sh`, tests, database | `build/stage-N` |
| **Web app UI** | `homemedia/web/` (HTML, CSS, JS, icons, fonts) | `ui/stage-N` |

They meet at **[API.md](API.md)** (what data the server provides) and
**[UI.md](UI.md)** (what the screens look like and do). Change those files to
agree on a change; don't change an endpoint in code without updating API.md
in the same pull request.

## Build stages

Each stage ends with something usable. The look is kept in one settings file
(colours, fonts, corner radius, spacing) so it's easy to adjust with the real
library.

| Stage | What gets built |
|---|---|
| **1. Foundation** | Profiles and logins (admin, members, kids with PIN and a Family-only rating cap; passwords stored hashed, secure sessions, admin-only actions; music apps get their own password, separate from the admin login); TMDB details and artwork (title logos, backdrops, poster colours for tinting); web app shell with Home, Library and detail pages; direct playback of iPhone-compatible files; external drive support in the installer, with backups also copied to the drive; noticing new files as they arrive instead of rescanning every 15 minutes (lets an external drive sleep) |
| **2. Playback** | Resume points per profile and Continue Watching (95% counts as watched); next-episode countdown and autoplay; captions (text subtitles converted, missing ones fetched); the "convert as little as possible" steps (play as is → repackage → audio only → overnight re-encode with Quick Sync); live away-from-home quality levels; remote stream limit |
| **3. Discovery** | Search with typo tolerance, actor/director/year filters, person pages, recent searches; Pick for me (moods, filters, three picks); My List; genre browsing |
| **4. Requests** | TMDB search with IMDb IDs; requests per profile with duplicate merging; Approve / Couldn't find it / Decline; auto-matching new files to requests by IMDb ID, asking the admin when unsure; Fix Match; alerts shown in the app only (a notification list with a badge; no phone push, email, ntfy or cloud services) |
| **5. Polish** | Skip Intro (repeated audio across episodes); scrubbing previews; playback health page; accessibility settings; tuning the look with the real library |

### Stage 1 progress

Server side built (branch `build/stage-1`): profiles and logins, TMDB details
and artwork, the stage 1 endpoints in [API.md](API.md), direct playback with
seeking, the status page moved to `/status`, external drive support in the
installer with backups copied to the drive.

Still to do for stage 1:
- **Music apps' own password**, separate from the admin login (on hold:
  video first).
- **Noticing new files as they arrive** instead of rescanning every 15 minutes.

Also added on this branch: install-arr.sh reads the folders from the settings
file (so it works with an external drive), install.sh no longer resets folder
permissions on re-runs, and an optional local-only USB backup
(`setup-usb-backup.sh`).
- The web app shell itself (UI session, `homemedia/web/`).

## Needed from the owner

- **TMDB API key** (free, themoviedb.org → Settings → API), put into
  `/etc/homemedia/config.toml` on the server. Never shared in chat.
- The laptop model and evening upload speed, to fill in the table above.
