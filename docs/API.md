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
  KIDS badge from `/api/me`. Titles with no known rating are hidden from kids.
  A title's rating comes from (first match wins): the admin
  (`PUT /api/admin/titles/{id}/rating`), then a folder named **Family**
  anywhere above the file (family; a show counts when all its episodes are in
  one), then TMDB. On title pages, admins also get `rating_source`: `admin`,
  `folder`, `tmdb` or `null`.
- `PATCH /api/me/settings` returns `{"settings": {…all settings…}}`.
- **Alerts are in-app only.** The `request_alerts` setting turns on
  notifications inside the app (a list with a badge) about requests. There is
  no phone push, email or ntfy.
- **Ratings** (`rating`): `family` (G, PG, TV-Y, TV-Y7, TV-G, TV-PG), `teen`
  (PG-13, TV-14), `adult` (R, NC-17, TV-MA) or `null` (unknown).
- **Error codes** used so far: `not_logged_in` (401), `wrong_password` /
  `wrong_pin` (401 at login, 403 when leaving a kids profile), `csrf`,
  `admin_only` (403), `not_found`, `missing_file` (404), `needs_preparing`,
  `profile_changed` (409), `too_many_attempts` (429), `bad_request`, `weak_password`, `bad_pin`,
  `last_admin`, `cant_delete_self` (400).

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
leaving a kids profile requires the household PIN; returns `204`. Both end
the session (the app then shows "Who's watching?"). From a kids profile,
`logout` also needs `{"pin": "…"}`, so it can't be used to get round the PIN.
If no household PIN has been set, no PIN is needed.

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
      "progress": {"seconds": 1022, "duration": 6780, "label": "1h 36m left"}},
     {"id": "vi7a7a", "kind": "episode", "title": "Guitar Basics", "year": 2020,
      "show": "sh9e8f", "episode": "S1 E3 · Chords",
      "art": {"still": "/api/art/vi7a7a/still?w=640"},
      "progress": {"seconds": 300, "duration": 660, "label": "6 min left"}}]},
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
"title": "Beach Day", "overview": "…", "runtime": 660, "still": "…", "progress": {…}, "watched": false}]}]`
and `"next_up": "vi…"` (the episode Play/Resume should start). For shows,
`progress` is `null` and `watched` is true when every episode is watched.

`progress.duration` (and `runtime`) can be `null` when it isn't known yet.

Missing artwork: art fields are `null`. The UI shows a coloured block using
`colors` with the title, as in the mockup.

`PUT /api/my-list/{id}` / `DELETE /api/my-list/{id}`.
`PUT /api/watched/{id}` / `DELETE /api/watched/{id}` (a show ID marks every
episode). All return `204`.

### Playback

`GET /api/play/{id}`

```json
{"url": "/api/stream/vi1a2b", "type": "video/mp4", "start_at": 1022,
 "captions": [{"label": "English", "lang": "en", "url": "/api/captions/vi1a2b/en.vtt"}],
 "next": {"id": "vi…", "title": "S1 E4 · Picnic"},
 "ticket": "1764700000.3f9c…"}
```

Stage 1 plays files the iPhone can play directly (MP4/M4V/MOV with H.264 or
HEVC tagged `hvc1`, and AAC/MP3/AC-3/E-AC-3/ALAC audio); `url` supports
seeking (HTTP Range). If a file can't be played yet: `409` with
`{"error": {"code": "needs_preparing", "message": "…"}}`. If the file has gone
(for example the drive is unplugged): `404` with code `missing_file`.
`captions` is always `[]` in stage 1, and `next` is `null` for movies and
last episodes. Stage 2 adds HLS URLs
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

### Admin (admin profiles only; others get `403 admin_only`)

`GET /api/admin/profiles`

```json
{"profiles": [{"id": "p2", "name": "Sam", "color": "#7FB2FF", "kind": "member", "needs": "password",
               "has_password": true, "has_pin": false}],
 "household_pin_set": true}
```

`POST /api/admin/profiles` with `{"name": "Sam", "kind": "member", "password": "…"}`
(optional `"pin"`, `"color"`); returns `201` and the profile with `needs`.
Admins need a password; members a password or a PIN; kids a PIN or nothing
(never a password). Passwords are at least 8 characters; PINs 4–8 digits.

`PATCH /api/admin/profiles/{id}` with any of `name`, `color`, `kind`,
`password`, `pin` (`null` or `""` removes a password/PIN). A new password,
PIN or kind logs that profile out everywhere.

`DELETE /api/admin/profiles/{id}`: `204`. The last admin, and the profile
you're using, can't be deleted.

`PUT /api/admin/household-pin` with `{"pin": "1234"}`: `204`.

`PUT /api/admin/titles/{id}/rating` with `{"rating": "family"}` (`"teen"`,
`"adult"`, or `null` for "not rated", which hides it from kids even in a
Family folder): sets a movie's or show's rating by hand, for your own videos
that TMDB doesn't know. Returns `{"id": "…", "rating": "family",
"rating_source": "admin"}`. Episodes take their show's rating (`400` if you
try one). `DELETE /api/admin/titles/{id}/rating` goes back to automatic
(Family folder, then TMDB) and returns the same shape.

`POST /api/admin/scan`: look for new videos now (and fetch their details);
`202`.

### Artwork

`GET /api/art/{id}/{poster|backdrop|logo|still}?w=342`: images cached on the
server, resized to the requested width.

## Later stages (shape to be filled in when built)

| Stage | Endpoints |
|---|---|
| 3 | `GET /api/search?q=&by=all\|title\|actor\|director&decade=` (results include `why`, typo `corrected_to`, people); `GET /api/people/{id}`; `POST /api/pick` with mood/genres/type/length/rating/unwatched → 3 titles |
| 4 | `GET /api/catalog/search?q=` (TMDB, with IMDb IDs); `GET/POST /api/requests`; admin: `POST /api/requests/{id}/approve\|decline\|cant_find`, `GET /api/admin/needs-check`, `POST /api/admin/match`; in-app notifications: `GET /api/notifications` (newest first, with an unread count for the badge; admins: new requests; requesters: approved / added / couldn't find), `POST /api/notifications/read` (mark some or all as read) |
| 5 | Intro/credits markers in `/api/play`; trickplay sprite URLs; `GET /api/admin/health` |
