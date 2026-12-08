# Running without a graphics card

The server works on any computer. A graphics card only makes one job
faster: **converting** videos that a browser can't play as they are. Without
a usable card (any Mac, a Windows or Linux computer with only Intel or AMD
graphics, or an NVIDIA card containers can't reach) the server converts
with the processor instead. This page explains what that costs and how to
keep playback smooth anyway.

## Is the graphics card being used?

- At the end of the install: **"Video conversion: nvenc"** means the NVIDIA
  card, **"none"** means the processor.
- In the app: the administrator's home page has a **Transcode** box with the
  same word.
- From a terminal: `curl http://localhost:8000/health` shows
  `"transcode_hw_accel"` (what's used now) and
  `"transcode_hw_accel_requested"` (what was asked for). If the card was
  asked for but failed, the first says `none`, and
  `docker compose logs backend | grep -i "graphics card"` says why. The server then
  tries the card again after 10 minutes.

## What costs what

| What you play | What the server does | Without a graphics card |
|---|---|---|
| MP4 with H.264 video (most downloads) | Nothing: **Direct stream**, the file as it is | No cost at all |
| H.264 video in MKV (with stereo AAC sound) | Repackages it, nothing re-encoded | Seconds, even for a whole film |
| H.264 video with surround or other sound | Keeps the picture, converts only the sound | Light: much faster than playback |
| HEVC/H.265, 10-bit/HDR, AV1, MPEG-2, DivX… | Really converts the picture | Uses the processor; starts in a few seconds and converts while you watch |
| Choosing **720p** or **480p** | Converts to a smaller picture | Uses the processor |
| Choosing another **audio language** | Converts | Uses the processor (sound only is cheap if the picture is H.264) |

Every conversion is **kept** (up to 50 GB of them by default), so a video
is only converted once per quality. At most two conversions run at the same
time, so the server stays responsive.

A modern processor (Apple M-series, or a recent 6-core-or-better Intel/AMD)
usually converts one or two 1080p videos while they play. 4K HEVC is the
hardest case: an older or low-power processor may not keep up, and the
picture then pauses to wait for the conversion.

## Ways to keep it smooth

Pick any of these; they add up.

### 1. Prefer files that play directly

**MP4 files with ordinary (8-bit) H.264 video and AAC sound play directly
in every browser**, on every device, at no cost to the server. (10-bit
H.264 is rare and still needs converting; see below for how to tell.) Safari (Mac, iPhone, iPad) also
plays HEVC in MP4 directly.

If you use **Radarr and Sonarr**, set their quality profiles to prefer
**1080p** over 4K, and **x264/H.264** releases over x265/HEVC. (In each app:
Settings → Profiles for the qualities; Settings → Custom Formats to score
"x265" or "HEVC" releases lower.) New downloads then mostly play directly.

### 2. Convert your library ahead of time

Converting once, overnight, beats converting while someone is waiting. The
free **HandBrake** app (<https://handbrake.fr>, for Mac, Windows and Linux)
is the easiest way:

1. Open the video (or a whole folder, for a batch).
2. Choose the preset **General → Fast 1080p30**. It makes an MP4 with H.264
   video and AAC sound. Video above 30 frames a second (such as 60 fps
   sports) is brought down to 30; slower video stays as it is. Tick **Web
   Optimized**. Check the **Audio** and **Subtitles** tabs: HandBrake may
   keep only one language, so add any others you want before starting.
3. Save it **outside the videos folder** (for example in a `converted`
   folder on the desktop), with the same file name, so only the ending
   changes (`Movie (2020).mkv` becomes `Movie (2020).mp4`).
4. Start it, and let it run overnight.

**HDR videos** (usually 4K HDR): check the result on a normal TV or screen
before replacing the original. If the colours look grey or washed out, keep
the original and let the server convert it while you watch instead.

Or, if you have **FFmpeg** (`brew install ffmpeg` on a Mac,
`sudo apt install ffmpeg` on Ubuntu, `winget install ffmpeg` on Windows),
make a `converted` folder **outside the videos folder**, open a terminal in
the folder that holds the video, and run (with your folder's path in place
of `converted/`, for example `~/Desktop/converted/`):

```bash
# 8-bit H.264 already, but in MKV or with surround sound: quick, the picture is kept as it is.
ffmpeg -i "Movie (2020).mkv" -map 0:V:0 -map "0:a:0?" -c:v copy -c:a aac -ac 2 -b:a 192k -movflags +faststart "converted/Movie (2020).mp4"

# Anything else (HEVC, 10-bit, 4K...): a full conversion to 1080p H.264. Slow, but only once.
# Not for HDR videos (see the HDR note above).
ffmpeg -i "Movie (2020).mkv" -map 0:V:0 -map "0:a:0?" -vf "scale=-2:'min(1080,ih)'" -c:v libx264 -preset slow -crf 20 -pix_fmt yuv420p -c:a aac -ac 2 -b:a 192k -movflags +faststart "converted/Movie (2020).mp4"

# Keep the first subtitles as a file next to the video (text subtitles only).
# Use the track's real language in the name: .en.srt for English, .es.srt for Spanish...
ffmpeg -i "Movie (2020).mkv" -map 0:s:0 "converted/Movie (2020).en.srt"
```

Which kind is your file? `ffprobe "Movie (2020).mkv"` (it comes with FFmpeg)
lists its tracks: `h264` with `yuv420p` is 8-bit H.264; `yuv420p10le` means
10-bit, which needs the full conversion. The commands keep **only the first
sound track** (`0:a:0`) and no subtitles inside the file: if a film has
several languages you want to keep, keep the original instead (the server
lets you pick any of its languages), or ask for a command for that file.

**Then replace the original, in this order:**

1. Move the old file **out** of the videos folder (keep it somewhere else
   until you're happy with the new one).
2. Then move the new file (and any `.srt`) **in**, where the old one was.

The server moves everyone's watch progress to the new file when it's
clearly the same video: the same show, season and episode
(`Show - S01E02`), or the same film title **and year** (`Movie (2020)`).
Convert outside the videos folder and keep this order: if the server sees
the new file while the old one is still there, it becomes a separate entry,
and the progress stays with the old one (which is removed 30 days later).

Picture-based subtitles (Blu-ray PGS, DVD) can't be shown in a browser and
can't be turned into `.srt` this way.

### 3. Choose a lower quality

In the player, **Quality → 720p** or **480p** makes a smaller conversion
that's quicker to make and to send. Each quality is converted once and
kept. Away from home, large files already start at 720p by themselves,
which also helps on a slow upload such as Starlink.

### 4. Keep converted copies longer

Converted copies are kept until they take more than about 50 GB; then the
least recently watched are removed (and converted again if someone plays
them). It's a target, not a hard limit: copies watched in the last 6 hours
or still being made are never removed, so leave some spare disk space
beyond it.
With plenty of disk space, keep more so fewer videos are ever converted
twice. Add this to `.env` (100 = 100 GB):

```
TRANSCODE_CACHE_MAX_GB=100
```

Then `docker compose up -d`.

### 5. Watch the original where you can

On a laptop or tablet at home, **Direct stream** sends the original file and
never converts anything. The player picks it whenever the browser can play
the file; if a file doesn't play, it switches to the converted version by
itself (unless you picked Direct stream by hand: then choose **HLS
(converted)** yourself).

### 6. Add a graphics card later

If conversions become the bottleneck, an **NVIDIA** card (in a Windows or
Linux computer) is the fix. Moving is painless: install on the new computer
([install.md](install.md)) with your saved `.env`, and restore last night's
backup ([backups.md](backups.md#restore-onto-a-new-computer)). Everyone's
accounts and progress come with it.

## Intel and AMD graphics

The server has a setting for Intel and AMD graphics on Linux
(`TRANSCODE_HW_ACCEL=vaapi`), but it isn't ready: the backend image doesn't
include the Intel/AMD video drivers yet, and it hasn't been tried on real
hardware. On Windows, Docker Desktop can only share NVIDIA cards with
containers, and on a Mac no graphics chip can be shared. So for now, Intel
and AMD graphics mean processor conversions, and the tips above apply.
