# Videos with Infuse

homemedia shares your videos folder with **Infuse** on iPhone, iPad, Apple TV
and Mac. Infuse adds posters, descriptions, cast and trailers by itself, plays
almost any format (MKV, HEVC, 4K, HDR), remembers where you stopped, and can
download for offline viewing.

## 1. Put videos on the server

From your Mac: Finder → **⌘K** → `smb://homemedia.local/media` → open the
**videos** folder. Make two folders inside it, **Movies** and **TV Shows**,
and drag your files in.

## 2. Name things so Infuse recognises them

This is the most important step. Infuse finds posters by reading the file and
folder names.

**Movies:** title, then the year in brackets:

```
videos/
  Movies/
    Inception (2010)/
      Inception (2010).mkv
      Inception (2010).en.srt        ← optional subtitles, same name + language
    The Matrix (1999).mp4            ← a folder per movie is optional
```

**TV shows:** a folder for the show, a folder per season, and `S01E01` in each
file name:

```
videos/
  TV Shows/
    The Office/
      Season 01/
        The Office - S01E01.mkv
        The Office - S01E02.mkv
      Season 02/
        The Office - S02E01.mkv
```

Tips:
- **The year matters for movies.** Without it, Infuse can pick the wrong
  movie, like a remake or one with the same name.
- Downloaded-style names like `Inception.2010.1080p.BluRay.x264.mkv` are fine;
  the extra words are ignored.
- **The status page tells you which files need fixing.** Open
  <http://homemedia.local:4533/status>, and under "⚠️ videos Infuse may not
  recognise" it lists each problem file with a suggested fix. Rename the
  file, then click **Scan for new music & videos**.

### Kids profiles and your own videos

Kids profiles in the homemedia app only show family-friendly titles. Movies
and shows get their rating from TMDB automatically, but your own videos (home
movies, courses, concert recordings) have none, so they're hidden from kids
until you say otherwise. Two ways to do that:

- **Put them in a folder named `Family`**, anywhere in the videos folder.
  Everything inside it counts as family-friendly:

  ```
  videos/
    Family/
      Home Videos/
        Beach Trip (2024).mp4
      Kids Courses/
        Drawing Basics/
          Season 01/
            Drawing Basics - S01E01.mp4
  ```

- **Or set the rating in the app** (admin only), on the title's page. That
  overrides everything, including the Family folder, so you can also hide a
  single video that's in it.

## 3. Connect Infuse

1. Install **Infuse** from the App Store.
2. Tap **Add Files** → **Add Share** → **WebDAV**. If you don't see that,
   go to Settings → Shares → Add Share.
3. Fill in:

   | Field | At home / Tailscale | With HTTPS ([SECURITY.md](SECURITY.md), step 2) |
   |---|---|---|
   | Address | `homemedia.local`, or `homemedia` with Tailscale | your address, like `homemedia.tail1234.ts.net` |
   | Port | `4533` | `443` |
   | HTTPS | off | on |
   | Path | `/dav` | `/dav` |
   | Username / password | your homemedia (music app) login | same |

   The status page (<http://homemedia.local:4533/status>) shows the exact values to use.

4. Save. Infuse scans the share and builds your library with posters, which
   takes a few minutes the first time.
5. Infuse may ask whether a folder holds movies or TV shows; answer it.
   This helps with matching.

**Away from home:** use the same Tailscale setup as for music
([SETUP.md, Part 6](SETUP.md#part-6-listen-away-from-home-tailscale)) and
set the address to `homemedia`.

## Good to know

- **Videos play in their original quality.** There's no conversion, so the
  laptop doesn't need to be powerful. Infuse handles every format itself.
- **Streaming away from home** sends the original file. Infuse can't lower
  the quality, so it needs a connection faster than the file. A typical 1080p
  movie needs about 5–10 Mbps (2–5 GB per hour), which can be all of
  Starlink's upload, especially in the evening, so expect stutters and use
  one remote viewer at a time. **For trips, download in Infuse first.**
  (homemedia's own video app, in [PLAN.md](PLAN.md), will lower the quality
  automatically instead.)
- **Offline downloads and some surround-sound formats** may need **Infuse
  Pro**, which is a paid upgrade.
- **Watch progress** syncs between your Apple devices through Infuse's own
  iCloud sync. It isn't stored on the server yet.
- **The share is read-only.** Infuse can't delete or change your files. To
  manage files, use the Finder shared folder.
- **CarPlay** never allows video, in any app.
