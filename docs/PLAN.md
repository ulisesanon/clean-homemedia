# homemedia plan

What's being built next, and the decisions behind it. The music server
(Subsonic API for Amperfy) and the video share for Infuse are already done;
this plan covers homemedia's **own video app**.

Design mockup (clickable iPhone prototype, browser, TV and admin screens):
<https://claude.ai/artifact/DGdzqYxef621qSVy5kMiwZ>

## The hardware it's tuned for

| | Known so far | To confirm |
|---|---|---|
| Server | Dell Latitude 7000-series: 64-bit Intel Core with **Quick Sync**, 8–16 GB memory, small SSD | Exact model (sticker on the bottom), e.g. 7490 |
| Video storage | USB 3 external drive | Size |
| Internet | Starlink standard plan: shared address (no port forwarding), upload usually ~5–25 Mbps | Actual evening upload speed (speedtest.net) |
| Remote access | Tailscale (required with Starlink) | — |

Update this table when the details are confirmed. Settings below that depend
on them are marked *(tune)*.

## Hardware-driven decisions

1. **Use Intel Quick Sync for video conversion.** ffmpeg uses the laptop's
   built-in video converter (VAAPI/QSV on Linux) instead of the main processor.
   - Live conversion: roughly 3–5 HD streams at once instead of about 1.
   - Overnight preparation runs much faster.
   - Fall back to normal (software) conversion automatically if the hardware
     converter isn't available, and log which one is in use.
2. **Quality levels tuned for Starlink's upload** *(tune)*. Prepared versions
   for streaming away from home are kept light so 1–2 remote viewers stay
   smooth:

   | Level | Resolution | Target bitrate | Used for |
   |---|---|---|---|
   | Original | as filed | as filed | At home, when the iPhone can play it directly |
   | High | 1080p | ~5 Mbps | Remote, good connection |
   | Medium | 720p | ~2.5 Mbps | Remote, typical Starlink evening |
   | Low | 480p | ~1 Mbps | Remote, poor connection or cellular data saver |

   The player picks the level automatically (HLS with several quality levels)
   and steps down rather than buffering. Profile setting "Quality on cellular"
   (Data saver / Automatic / Best) nudges the choice.
3. **Limit simultaneous remote streams** (admin setting, default **2**)
   *(tune)*. A third remote viewer gets a friendly "the server is busy away
   from home, try a lower quality or try again shortly" message instead of
   everyone buffering. Streams from inside the home network are never limited.
   The admin dashboard shows a "Now playing" list.
4. **External drive support in the installer.** The installer should detect a
   USB drive, mount it at the same place on every boot, and point the videos
   folder at it, so a reboot never leaves the server looking at an empty
   folder. No reformatting without an explicit yes.

## Build stages

Each stage ends with something usable. The look is kept in one settings file
(colours, fonts, corner radius, spacing) so it's easy to adjust with the real
library.

| Stage | What gets built |
|---|---|
| **1. Foundation** | Profiles and logins (admin, members, kids with PIN and a Family-only rating cap); TMDB details and artwork (title logos, backdrops, poster colours for tinting); web app shell with Home, Library and detail pages; direct playback of iPhone-compatible files; external drive support in the installer |
| **2. Playback** | Resume points per profile and Continue Watching (95% counts as watched); next-episode countdown and autoplay; captions (text subtitles converted, missing ones fetched); overnight preparation with Quick Sync: iPhone-friendly versions, stereo tracks, the quality levels above; remote stream limit |
| **3. Discovery** | Search with typo tolerance, actor/director/year filters, person pages, recent searches; Pick for me (moods, filters, three picks); My List; genre browsing |
| **4. Requests** | TMDB search with IMDb IDs; requests per profile with duplicate merging; Approve / Couldn't find it / Decline; auto-matching new files to requests by IMDb ID, asking the admin when unsure; Fix Match; alerts via ntfy and/or email |
| **5. Polish** | Skip Intro (repeated audio across episodes); scrubbing previews; playback health page; accessibility settings; tuning the look with the real library |

## Needed from the owner

- **TMDB API key** (free, themoviedb.org → Settings → API), put into
  `/etc/homemedia/config.toml` on the server. Never shared in chat.
- The laptop model and evening upload speed, to fill in the table above.
