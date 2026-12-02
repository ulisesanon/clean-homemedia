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
 "next": {"id": "vi…", "title": "S1 E4 · Picnic"}}
```

Stage 1 plays files the iPhone can play directly; `url` supports seeking
(HTTP Range). If a file can't be played yet: `409` with
`{"error": {"code": "needs_preparing", "message": "…"}}`. Stage 2 adds HLS URLs
(`type: application/vnd.apple.mpegurl`) and intro/credits markers.

`POST /api/progress` with `{"id": "vi1a2b", "seconds": 1100, "duration": 9180}`
every ~10 seconds while playing and on pause/close. 95%+ counts as watched.

### Artwork

`GET /api/art/{id}/{poster|backdrop|logo|still}?w=342`: images cached on the
server, resized to the requested width.

## Later stages (shape to be filled in when built)

| Stage | Endpoints |
|---|---|
| 3 | `GET /api/search?q=&by=all|title|actor|director&decade=` (results include `why`, typo `corrected_to`, people); `GET /api/people/{id}`; `POST /api/pick` with mood/genres/type/length/rating/unwatched → 3 titles |
| 4 | `GET /api/catalog/search?q=` (TMDB, with IMDb IDs); `GET/POST /api/requests`; admin: `POST /api/requests/{id}/approve|decline|cant_find`, `GET /api/admin/needs-check`, `POST /api/admin/match` |
| 5 | Intro/credits markers in `/api/play`; trickplay sprite URLs; `GET /api/admin/health` |
