# homemedia web app

The screens people use to watch: Who's watching, Home, Library, title pages,
the player and Profile. Plain files: nothing to install or build. The server
serves this folder at `/` (see docs/UI.md and docs/API.md).

## Try it without the server (demo mode)

From the repository folder:

```
python3 -m http.server 8765 --directory homemedia/web
```

Then open <http://localhost:8765/?demo> in a browser. It uses built-in sample
movies and shows (`js/mock.js`) instead of the server.

- Logins: any password works except `wrong`; Alex's PIN and the Kids PIN are `1234`.
- Demo mode lasts only for that browser tab: open a new tab without `?demo`
  and you're back on the real server (or add `?demo=off`).
- `?demo=empty` shows the empty library, `?demo=offline` shows "Can't reach
  homemedia".
- Nosferatu shows the "Getting this one ready" message the player gives for
  files that still need converting.

## What's where

| Path | What |
|---|---|
| `theme.css` | **All colours, fonts, type sizes, spacing and corner radii.** Change the look here. |
| `app.css` | Layout of every screen (uses the values from `theme.css`). |
| `index.html` | The page that loads everything. |
| `js/app.js` | Start-up, which screen to show, tab bar, swipe back. |
| `js/api.js` | Every request to the server (one function per endpoint in docs/API.md). |
| `js/screens/` | One file per screen. |
| `js/ui.js` | Shared pieces: posters, tiles, toggles, PIN pad, loading and error states. |
| `js/mock.js` | The pretend server used in demo mode. |
| `vendor/` | Preact + htm, a tiny UI library, stored here so nothing loads from the internet. |
| `fonts/` | IBM Plex Sans (text) and Space Grotesk (headings), self-hosted, SIL Open Font License. |
| `icons/`, `manifest.webmanifest` | Home Screen icon and "Add to Home Screen" settings. |
| `sw.js` | Keeps a copy of the app on the phone so it can say "Can't reach homemedia" when the server is off (works over HTTPS). |
| `demo/` | A 15-second test video and captions for demo mode. |

## Installing on iPhone

Open the app in Safari, tap Share, then **Add to Home Screen**. It opens
full-screen with its own icon.
