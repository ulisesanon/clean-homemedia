# homemedia app API (contract between server and web app)

The web app (`homemedia/web/`) talks to the server only through these JSON
endpoints. Two sessions build them separately:

- **Server session** implements the endpoints (Python, `homemedia/`).
- **UI session** builds the screens (`homemedia/web/`) against this contract,
  using the sample responses here (or a small fake server) until the real
  endpoints exist.

**Changing this file is how the two sides agree on a change.** Don't change an
endpoint's shape in code without updating this file in the same pull request.

## Conventions

- Base path `/api`. JSON in and out. Times in seconds; dates ISO 8601.
- **Login session:** an `HttpOnly`, `SameSite=Lax` cookie set by
  `POST /api/login`, `Secure` when served over HTTPS. Requests that change
  something must also send the header `X-Requested-With: homemedia`
  (simple CSRF protection).
- **Errors:** HTTP status plus `{"error": {"code": "not_found", "message": "Human-readable text"}}`.
  `401` = not logged in, `403` = not allowed (e.g. kids profile, not admin),
  `429` = too many wrong passwords/PINs (see `Retry-After`).
- **IDs** are opaque strings. Title IDs start with `vi` (videos are per file;
  a show groups its episodes under a show ID starting with `sh`).
- **Images** are served by the server at the URLs it returns. The UI never
  calls TMDB directly.
- **Kids profiles:** the server filters everything (lists, search, details) to
  Family-rated titles. The UI doesn't need to filter, but should show the
  KIDS badge from `/api/me`.
- **Ratings** (`rating`): `family` (G, PG, TV-Y, TV-Y7, TV-G, TV-PG), `teen`
  (PG-13, TV-14), `adult` (R, NC-17, TV-MA) or `null` (unknown). On title
  pages, admins also get `rating_source`: `admin`, `folder`, `tmdb` or `null`.

## Stage 1 endpoints

### Profiles and login

`GET /api/profiles`: no login needed. For the "Who's watching?" screen.

```json
{"profiles": [
  {"id": "p1", "name": "You", "color": "#F2A541", "kind": "admin", "needs": "password"},
  {"id": "p2", "name": "Sam", "color": "#7FB2FF", "kind": "member", "needs": "password"},
  {"id": "p4", "name": "Kids", "color": "#FF8A7A", "kind": "kids", "needs": "nothing"}
]}
```

`needs` is what the login asks for: `password`, `pin` or `nothing`.

`POST /api/login` with `{"profile": "p2", "password": "…"}` (or `"pin"`).
Returns `/api/me`'s body and sets the session cookie.

`POST /api/logout`. `POST /api/switch-profile` with `{"pin": "1234"}`:
leaving a kids profile requires the household PIN; returns `204`.

`GET /api/me`

```json
{"profile": {"id": "p2", "name": "Sam", "color": "#7FB2FF", "kind": "member"},
 "settings": {"autoplay": true, "auto_skip_intro": false, "captions": true,
              "caption_style": "default", "cellular_quality": "auto",
              "audio_descriptions": false, "larger_text": false, "reduce_motion": false,
              "request_alerts": true}}
```

`PATCH /api/me/settings` with any subset of `settings`. Allowed values:
`caption_style` is `default`, `large` or `high_contrast`; `cellular_quality`
is `saver`, `auto` or `best`; the rest are `true`/`false`.

### Home

`GET /api/home`: rows in display order. Empty rows are left out.

```json
{"featured": {"id": "vi1a2b", "title": "Metropolis", "year": 1927, "runtime": 9180,
              "genres": ["Sci-fi", "Drama"], "rating": "teen",
              "art": {"backdrop": "/api/art/vi1a2b/backdrop?w=1280", "logo": "/api/art/vi1a2b/logo?w=600"},
              "colors": {"bg": "#C9A227", "fg": "#1B1608"}, "progress": null},
 "rows": [
   {"key": "continue", "title": "Continue watching", "items": [
     {"id": "vi3c4d", "kind": "movie", "title": "Charade", "year": 1963,
      "art": {"still": "/api/art/vi3c4d/backdrop?w=640"},
      "progress": {"seconds": 1022, "duration": 6780, "label": "1h 36m left"}}]},
   {"key": "my_list", "title": "My list", "items": ["…poster items…"]},
   {"key": "recent", "title": "Recently added", "items": [
     {"id": "sh9e8f", "kind": "show", "title": "Guitar Basics", "badge": "3 new lessons",
      "art": {"poster": "/api/art/sh9e8f/poster?w=342"}}]},
   {"key": "shows", "title": "Shows & collections", "items": ["…"]}
 ],
 "genres": ["Action", "Comedy", "Drama", "Family", "Horror"]}
```

`DELETE /api/continue/{id}`: remove from Continue watching.

### Library

`GET /api/library?type=all|movie|show&genre=Comedy&sort=added|title|year&offset=0&limit=60`

```json
{"total": 128, "items": [
  {"id": "vi1a2b", "kind": "movie", "title": "Metropolis", "year": 1927,
   "art": {"poster": "/api/art/vi1a2b/poster?w=342"}, "colors": {"bg": "#C9A227", "fg": "#1B1608"}}]}
```

### Title details

`GET /api/titles/{id}`

```json
{"id": "vi1a2b", "kind": "movie", "title": "Metropolis", "year": 1927, "runtime": 9180,
 "rating": "teen", "genres": ["Sci-fi", "Drama"],
 "overview": "In a towering city of the future…",
 "directors": [{"name": "Fritz Lang", "person": "pe55"}],
 "cast": [{"name": "Brigitte Helm", "person": "pe56"}],
 "art": {"backdrop": "…", "logo": "…", "poster": "…"},
 "colors": {"bg": "#C9A227", "fg": "#1B1608", "tint": "#2A2617"},
 "in_my_list": false, "watched": false,
 "progress": {"seconds": 0, "duration": 9180},
 "imdb_id": "tt…", "tmdb_id": 123}
```

Shows add `"seasons": [{"number": 1, "episodes": [{"id": "vi…", "number": 3,
"title": "Beach Day", "runtime": 660, "still": "…", "progress": {…}, "watched": false}]}]`
and `"next_up": "vi…"` (the episode Play/Resume should start).

Missing artwork: art fields are `null`. The UI shows a coloured block using
`colors` with the title, as in the mockup.

`PUT /api/my-list/{id}` / `DELETE /api/my-list/{id}`.
`PUT /api/watched/{id}` / `DELETE /api/watched/{id}`.

### Playback

`GET /api/play/{id}`

```json
{"url": "/api/stream/vi1a2b", "type": "video/mp4", "start_at": 1022,
 "captions": [{"label": "English", "lang": "en", "url": "/api/captions/vi1a2b/en.vtt"}],
 "next": {"id": "vi…", "title": "S1 E4 · Picnic"},
 "ticket": "1764700000.3f9c…"}
```

Stage 1 plays files the iPhone can play directly; `url` supports seeking
(HTTP Range). If a file can't be played yet: `409` with
`{"error": {"code": "needs_preparing", "message": "…"}}`. Stage 2 adds HLS URLs
(`type: application/vnd.apple.mpegurl`) and intro/credits markers.

`POST /api/progress` with `{"id": "vi1a2b", "seconds": 1100, "duration": 9180, "ticket": "…"}`
every ~10 seconds while playing and on pause/close. 95%+ counts as watched.
Returns `{"watched": true|false, "ticket": "…"}`. Posting progress puts a
title back in Continue watching if it was removed.

**Playback ticket.** `GET /api/play/{id}` also returns `"ticket": "…"`, tied to
the profile and the video and valid for 6 hours. Every progress save must
send it; each save returns a fresh one (use the newest, so pausing for hours
keeps working). If the ticket is missing, expired, for another video, or the
session is now a different profile (someone switched profile while the player
was still open), the answer is `409` with code `profile_changed` and **nothing
is saved**. The app should stop saving progress for that player.

### Admin: title ratings (admin profiles only; others get `403 admin_only`)

`PUT /api/admin/titles/{id}/rating` with `{"rating": "family"}` (`"teen"`,
`"adult"`, or `null` for "not rated", which hides it from kids even in a
Family folder): sets a movie's or show's rating by hand, for your own videos
that TMDB doesn't know. Returns `{"id": "…", "rating": "family",
"rating_source": "admin"}`. Episodes take their show's rating (`400` if you
try one). `DELETE /api/admin/titles/{id}/rating` goes back to automatic
(Family folder, then TMDB) and returns the same shape.

### Artwork

`GET /api/art/{id}/{poster|backdrop|logo|still}?w=342`: images cached on the
server, resized to the requested width.

## Proposed (needs server agreement)

> **Not agreed yet.** The UI session added these so the screens could be
> designed and built against sample data (`homemedia/web/js/mock.js`). The
> server doesn't send them yet. Every one is **optional**: when a field or
> parameter is missing, the web app hides the control or line that uses it.
> The server session should confirm, change or reject each item here before
> it moves up into the stage sections above.

### P1. Technical details on titles

`GET /api/titles/{id}` adds an optional `tech` object (for a show: the most
common values across its episodes).

```json
"tech": {"resolution": "2160p", "hdr": "HDR10", "video_codec": "HEVC",
         "audio_codec": "DTS-HD MA", "audio_channels": "5.1",
         "container": "MKV", "size": 18400000000}
```

- `resolution`: vertical size as `"2160p"`, `"1080p"`, `"720p"`, `"480p"` …
  The UI shows 2000+ as **4K**, 1000+ as **1080p**, 700+ as **720p**, else **SD**.
- `hdr`: `"HDR10"`, `"HDR10+"`, `"Dolby Vision"`, `"HLG"` or `null` (SDR).
- `audio_channels`: `"1.0"`, `"2.0"`, `"5.1"`, `"7.1"`. `size` is bytes.
- Any key may be missing or `null`. Without `tech` the title page shows no
  specs and no Technical block.

### P2. Library filters and facets

`GET /api/library` takes three more optional parameters, combined with the
existing `type`, `genre`, `sort`, `offset`, `limit`:

| Parameter | Values | Meaning |
|---|---|---|
| `unwatched` | `true` | Only titles this profile hasn't finished (for shows: any episode unwatched) |
| `decade` | `1950` | Year from 1950 to 1959 |
| `resolution` | `4k`, `1080p`, `720p`, `sd` | Picture size bucket (same rule as P1) |

The response adds `facets`: the choices worth offering for this profile's
whole library (not narrowed by the current filters), so the UI never offers a
filter that can only return nothing.

```json
{"total": 2414, "items": ["…"],
 "facets": {"genres": ["Comedy", "Drama"], "decades": [2020, 2010, 1950],
            "resolutions": ["4k", "1080p", "720p", "sd"], "unwatched": true}}
```

Without `facets` the app shows only Type, Genre (from `/api/home`) and Sort,
exactly as in stage 1, and never sends the new parameters.

### P3. Player: audio tracks, up-next queue, credits time

`GET /api/play/{id}` adds three optional fields:

```json
"audio_tracks": [{"id": "a1", "label": "English", "lang": "en", "detail": "DTS-HD MA 5.1", "default": true},
                 {"id": "a2", "label": "English · Commentary", "lang": "en", "detail": "AAC 2.0"}],
"queue": [{"id": "vi…", "title": "S1 E4 · Picnic", "runtime": 540, "still": "/api/art/vi…/still?w=320"}],
"credits_at": 1260
```

- `audio_tracks`: what's in the file. The browser does the switching
  (`video.audioTracks`, Safari, for HLS and multi-audio MP4); this list lets
  other browsers at least show what's there. One track or missing: no Audio
  section.
- `queue`: the next few episodes (up to 3), first one equal to `next`. Missing:
  the panel's Up next list shows `next` alone.
- `credits_at`: seconds where the credits start; the Up next card appears
  there (this is the stage 2 credits marker). Missing: the last 20 seconds.

Subtitle timing and playback speed need nothing from the server.

### P4. Home hub: linking and dating items

`GET /api/home` items gain optional fields so the app can mix "in progress"
and "new" in one Continue watching row without showing a title twice:

- Continue watching items: `"title_id": "sh9e8f"` (the show an episode
  belongs to; for a movie the same as `id`). Missing: the app compares `id`.
- Recently added items: `"added_at": "2026-11-30T18:04:00Z"`,
  `"watched": false`, and `"art": {"poster": "…", "backdrop": "…"}` (a 16:9
  picture for the tile). Missing: the tile says "Movie"/"Show" or the year
  instead of "Added 2 days ago", treats the item as unwatched, and uses a
  colour block for the picture.

## Later stages (shape to be filled in when built)

| Stage | Endpoints |
|---|---|
| 3 | `GET /api/search?q=&by=all|title|actor|director&decade=` (results include `why`, typo `corrected_to`, people); `GET /api/people/{id}`; `POST /api/pick` with mood/genres/type/length/rating/unwatched → 3 titles |
| 4 | `GET /api/catalog/search?q=` (TMDB, with IMDb IDs); `GET/POST /api/requests`; admin: `POST /api/requests/{id}/approve|decline|cant_find`, `GET /api/admin/needs-check`, `POST /api/admin/match` |
| 5 | Intro/credits markers in `/api/play`; trickplay sprite URLs; `GET /api/admin/health` |
