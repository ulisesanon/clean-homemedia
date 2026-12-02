# homemedia web app: design spec

What the web app looks like and how it behaves. Built from the approved
clickable mockup: <https://claude.ai/artifact/DGdzqYxef621qSVy5kMiwZ>
(iPhone prototype, browser, TV, admin, loading/offline/empty states). If this
file and the mockup disagree, **this file wins**: it includes fixes from the
usability review.

Data comes from the server through [API.md](API.md). The build order is in
[PLAN.md](PLAN.md).

## Technical approach

- **No build tools.** Plain HTML, CSS and JavaScript modules in
  `homemedia/web/`, served as-is by the server. Nothing to install or compile
  on the laptop. A tiny framework loaded as a module file (e.g. Preact + htm,
  vendored into the repo, not loaded from a CDN) is fine.
- **Where it lives:** the web app is served at `/`. The current status page
  moves to `/status` (server session).
- **Installable:** a web app manifest and icons, so "Add to Home Screen" on
  iPhone opens it full-screen with its own icon.
- **Phone first**, then iPad and desktop browsers (fluid layout), then a TV
  layout (large type, focus states) for AirPlay and later Apple TV.
- **All design tokens in one file** (`web/theme.css`) so the look can be tuned
  later with the real library.
- **Apple-native feel**, following Apple's Human Interface Guidelines (iOS):
  large titles that collapse into a compact bar on scroll, an iOS tab bar,
  segmented controls, grouped inset lists like iOS Settings, bottom sheets
  with a grabber, 44pt touch targets, player controls laid out like the
  iPhone's own player. Text uses the device's **system font** (SF Pro on
  iPhone, iPad and Mac). **SF Pro fonts and SF Symbols are not shipped**:
  Apple's licence doesn't allow them in web apps, so no font files are bundled
  and the icons are homemedia's own drawings in a similar line style.

## Design tokens

Style: **Apple-native feel** (see Technical approach) in a **warm gray**
palette with one **amber accent**. Every value below lives in
`web/theme.css`; `app.css` uses only these variables (no raw colours, no
one-off spacing).

| Token | Value | Use |
|---|---|---|
| `--bg` | `#131211` | Page background (dark theme) |
| `--surface` | `#1B1A18` | Grouped lists, cards, sheets, notices |
| `--surface-2` / `--surface-3` | `#24221F` / `#2E2B28` | Hover / pressed rows, loading placeholders |
| `--surface-4` | `#45413C` | Selected segment of a segmented control |
| `--glass-strong` / `--track` | 12% / 16% warm white | Tinted button and chip fills, segmented track, switch off |
| `--border` | `#36332F` | Separators, drawn as `--hairline` (0.5px; inset from the left in lists) |
| `--text` | `#ECE8E1` | Main text |
| `--text-soft` | `#D4CFC7` | Text on artwork and tinted pages |
| `--muted` | `#A8A39A` | Secondary text (7:1 on `--bg`, 6:1 on title tints) |
| `--disabled` | `#7D786F` | Greyed-out controls |
| `--accent` | `#F2A541` (hover `#FFBE66`) | Filled buttons, selected tab, switches on, progress, focus ring |
| `--on-accent` | `#1A1206` | Text on accent |
| `--ok` / `--info` / `--danger` | `#6EDBA8` / `#7FB2FF` / `#FF8A7A` | Added / Approved / errors |
| `--material` | translucent warm gray + blur | Bars and cards over video and artwork |
| Fonts | **System font** for everything: `-apple-system, BlinkMacSystemFont, system-ui, "Segoe UI", Roboto, …` (SF Pro on Apple devices); `ui-rounded` for profile initials | Nothing downloaded. SF fonts are not bundled (licence) |
| Type scale | iOS text styles: caption 2 11 · caption 1 12 · footnote 13 · subheadline 15 · body 17 · title 2 22 · large title 34 · title page `clamp(34px, 9vw, 68px)` | `--fs-label` … `--fs-display` |
| Numbers | `font-variant-numeric: tabular-nums` | Times, counts, years, episode codes (`.num`) |
| Space | 4 · 8 · 12 · 16 · 24 · 32 · 48 · 64 px | `--space-1` … `--space-8` |
| Radius | posters and episode pictures 8, lists and cards 12, buttons 12, chips and pull-down buttons 8, banner 14, sheets 14, segmented control 9 (thumb 7) | Icon buttons, avatars, switches and PIN keys are round, as on iOS |
| Sizes | buttons 44, large buttons 50, navigation bar 44, segmented control 32 (with a 44pt tap area), tab bar 49 + safe area | |
| Shadows | only toasts, dialogs, menus (`--shadow-pop`) and the segmented thumb / switch knob (`--shadow-thumb`) | |
| Touch targets | **at least 44×44 pt** | Everything tappable |

**Chips** are filled rounded rectangles. **Tab bar**: full-width translucent
bar at the bottom (icon over label on phone, icon beside label on iPad and
desktop), selected tab in accent.

Posters with no artwork: a block in the title's `colors.bg` with the title in
bold in `colors.fg`, the year above (as in the mockup).

## Navigation

- **Who's watching?** first, then remember the last profile on that device
  (show the picker again only after switching or a long time away).
- **Four tabs:** Home · Search · Library · Profile. Request lives inside
  Search; Pick for me is a big button on Home.
- Tab bar is hidden on full-screen views (title page, player, Pick for me results).
- Swipe back from the left edge everywhere (standard iPhone behaviour).

## Screens

### Who's watching? (stage 1)
2×2 grid of large rounded-square avatars (initial + profile colour), name,
small tag (Admin / Family titles only). Password or PIN prompt when the
profile needs one. "Manage profiles" (admin) at the bottom.

### Home (stage 1)
Order, top to bottom:
1. Header: logo, KIDS badge on kids profiles, profile avatar (→ Profile).
2. **Featured banner** (~340 px tall on phone): backdrop, the title logo
   (or the title in bold caps with thin rules above and below), a
   dark band with year · runtime · genres, **Play/Resume** (accent) and
   **More info**.
3. **Continue watching hub**: one sideways row that mixes what you're in the
   middle of with what's new. First the in-progress 16:9 tiles (progress bar,
   "34 min left", a 44 px ✕ that removes the item with the toast "Removed from
   Continue watching"), then a thin vertical "NEW" divider, then up to 8
   recently added titles you haven't started ("NEW" label on the picture,
   "Added 2 days ago" or "3 new lessons"; tap opens the title page). A segmented
   control **All · In progress · New** (with counts) narrows the row; **See All**
   → Library. Hidden when both are empty.
4. **Pick for me** card (accent) → Pick for me.
5. **My list** (only if not empty).
6. **Browse by genre**: 44 px chips → Library filtered by that genre.
7. **Shows & collections**.

(Before the hub, "Recently added" was its own poster row; it now lives inside
the hub, so new titles appear once, near the top.)

### Library (stage 1)
Large title ("Library", or the genre) with the count ("2,414 titles", tabular
numbers) beside it; on scroll it collapses into a compact bar with the title
in small type. A **filter bar that sticks under it** while you scroll: All/Movies/Shows switch, then one row of
compact controls (sideways-scrolling on phone): **Unwatched** (checkbox
button), **Genre**, **Year** (decades), **Quality** (4K / 1080p / 720p / SD),
**Sort** (Recently added / A–Z / Year), and **Clear (n)** when filters are on.
Each is an iOS pull-down button showing its name and choice ("Genre Comedy ⌄")
that opens the phone's own picker; a control that's set turns accent. Unwatched,
Year and Quality appear only when the server sends `facets` (proposed, see
API.md "Proposed"). Filters are kept in the address
(`#/library?genre=Comedy&unwatched=1&decade=1950&res=4k`). 3-column poster
grid on phone, more columns on wider screens; 60 posters load at a time as
you scroll, off-screen posters aren't drawn (`content-visibility`), images load
lazily. Empty: "Nothing here yet. Try another genre or type." With filters:
"Nothing matches these filters." + **Clear filters**.

### Title page (stage 1)
Laid out like a cinema "title card" (owner's reference, Dec 2026):
- **Title card** at the top: backdrop (or colour block) filling the card, with
  the details on top of it: small "Movie" / "Show · 6 episodes" label, title
  logo (or the title in bold), meta line + rating badge, genre chips
  (→ Library), overview (3 lines, "More" to expand), then **Play/Resume/Play
  again** (accent) and **My list** (toggles, toast), **Mark watched**,
  **Download in app** (greyed out; offline needs the future native app).
  Back button in the top-left corner. Page background tinted from
  `colors.tint`.
  - Phone: artwork across the top, details below it fading out of the
    artwork; Play full width, the other three in a row.
  - iPad/desktop: rounded card with the details on the left over a dark
    shade, buttons in one row.
- Shows: **Seasons selector right under the title card** (Season 1 / Season 2
  shown as an iOS pull-down button, "Season 1 ⌄", that opens the phone's own
  picker; a show with one season shows "Season 1" as a plain heading), then **Episodes as a sideways-scrolling row** of 16:9 thumbnails,
  each with a progress bar under it, "E3 Beach Day" and "11 min · Watched /
  New / 8 min left". The episode that's up next is outlined in accent, labelled
  "Up next" and scrolled into view. Episodes with no picture show a block in the
  title's colour with "E03".
- **Specs in the meta line** when the server sends them (proposed `tech`,
  see API.md "Proposed"): picture size (4K / 1080p / 720p / SD), HDR format,
  and surround sound (5.1 / 7.1) as plain text separated by "·", as in the TV app.
- **About** below the episodes: on iPad/desktop three columns (poster, Credits,
  Technical); on phone Credits then Technical stacked (the artwork is already at
  the top). Credits: "Directed by" and "Starring" names (→ person page, stage 3).
- **Admins only:** a "Rating" pull-down (Automatic / Family / Teen / Adult /
  Not rated) with a note on where the rating came from, so your own videos can
  be shown on the Kids profile (`PUT`/`DELETE /api/admin/titles/{id}/rating`).
  Technical: Video (4K (2160p) · HDR10 · HEVC), Audio (DTS-HD MA · 5.1), File
  (MKV · 18.4 GB). Lines without data are left out; no data, no block.

### Player (stage 1 basic, stage 2 and 5 extras)
- Native `<video>` (so AirPlay and Picture in Picture work), custom controls
  on top, **laid out like the iPhone's own player**: top-left a round close
  (✕) button, top-right **AirPlay**; in the middle −10 s, play/pause (large
  white glyph, no filled circle) and +10 s; at the bottom the title and
  episode on the left with **captions** and **more** (⋯, opens the settings;
  a small accent dot when speed or subtitle timing is changed) on the right,
  then a thin white scrubber that thickens while dragged, with elapsed and
  remaining time (tabular) under its ends. The speed ("1.5×") shows next to
  the buttons when it isn't normal.
- **Settings panel**: a bottom sheet with a grabber on phone, a floating
  translucent panel above the controls on iPad/desktop (like a popover); each
  section a grouped inset list, the choice marked with a checkmark:
  - **Subtitles**: Off / each language; **Timing** iOS stepper (−/+ 0.25 s, up to
    ±10 s, "Subtitles later/earlier", Reset). Done in the browser by moving
    the caption cues.
  - **Audio**: shown only with 2+ tracks. Switchable where the browser can
    (Safari); elsewhere the list is shown with a note.
  - **Speed**: a segmented control, 0.5× · 0.75× · Normal · 1.25× · 1.5× · 2× (`playbackRate`).
  - **Up next**: the next few episodes (01, 02, 03 with length), tap to play.
- **Up next card** at the credits (server `credits_at`, else the last 20 s):
  thumbnail, "Up next in 8", episode name, **Play now** / **Cancel**, an accent
  line that runs down with the countdown. With Autoplay off it waits for a tap.
  The countdown pauses while the video is paused.
- Stage 5: **Skip intro** button (top-right of the video), scrubbing
  preview image above the timeline.
- Captions use the style chosen in settings (Default / Large / High contrast).

### Search (stage 3) and requests (stage 4)
- Search box; **Filters** button (shows a count when filters are on). Filters
  stay hidden until you type or tap Filters: Everything/Title/Actor/Director
  and decades.
- Empty box: Recent searches (Clear), suggestions, **Your requests** with
  status pills Requested / Approved / Added (hidden on kids profiles).
- Results: "Showing results for **Keaton**" when a typo was corrected; person
  cards; titles with **View** (in library) or **Request** (not yet), and a
  "Starring …" / "Directed by …" line explaining the match; "Matched on IMDb".
- Request sheet: poster, title, year, type, "Matched on IMDb ✓", seasons
  choice for shows, optional note, **Send request** → toast.

### Person page (stage 3)
Avatar/photo, name, roles; "In your library" posters; "Not on homemedia yet"
with Request buttons.

### Pick for me (stage 3)
Mood (Any / Something light / Edge of my seat / Big ideas); "Not watched yet"
switch; **More filters** (collapsed, shows "2 set"): genres, type, length,
rating (hidden on kids). Sticky bottom: "7 titles match" + **Show me three**.
Results: three swipeable cards (Play, Info), **Shuffle again**.

### Profile and settings (stage 1 basic)
Avatar, name, **Switch** (kids → PIN pad). Sections: Playback (autoplay, auto
skip intros, quality on cellular), Captions & accessibility (caption style
with live preview, audio descriptions, larger text, reduce motion),
Notifications ("Request updates", sub-text "Shown in the app": alerts are in-app only, never phone push or email), Downloads note, **Admin dashboard** (admins),
and the TMDB credit: "This product uses the TMDB API but is not endorsed or
certified by TMDB."

### Admin dashboard (stage 4–5, desktop layout)
New requests (merged duplicates: "Sam and Alex want this"; Approve / Couldn't
find it / Decline), Needs your check, Fix match, Preparing videos, Playback
health, Server. See the mockup's admin artboard.

### States (stage 1)
Loading placeholders (grey blocks, no spinners), "Can't reach homemedia"
(suggests Tailscale; Try again), empty library first run ("Nothing here yet …
How to add videos"), toasts at the top for confirmations.

## Accessibility (all stages)
Real `<button>`/`<a>` elements; `aria-label` on icon-only buttons;
`aria-pressed`/`role="switch"` on toggles; text contrast 4.5:1; respects
reduce motion and larger text; captions on by default when available.
