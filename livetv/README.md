# Live TV files

Live TV needs two things from your TV provider (or any IPTV source):

1. **A channel playlist** (an `.m3u` or `.m3u8` file). It lists the channels and where each one's video comes from.
2. **A programme guide** (an XMLTV file, usually `.xml`). It lists what's on and when. This one is optional: without it, channels still play, but "Now" and "Next" stay empty.

## Setting it up (the easy way: on the Live TV page)

Sign in with an administrator account, open **Live TV**, and use the **Channel playlist** box at the top:

- **Paste a link**: paste the M3U link your provider gave you (it often looks like `http://provider.example/get.php?username=...&password=...&type=m3u_plus`) and press **Use this link**.
- **Upload a file**: pick the `.m3u` or `.m3u8` file from your computer (up to 50 MB).

The server reads the playlist straight away. If it finds channels, they appear in the guide below; if not (a wrong link, or a file that isn't a playlist), you get a message and nothing changes. The link is kept on your server and only ever shown shortened, because IPTV links usually contain your account's login. An uploaded file is kept in the database, so the hourly refresh keeps working.

For safety, a link added on the page must be on the public internet: links to your home network (for example a TV tuner at `192.168.1.20`) are refused, and so are channels in a page-added playlist that point there. To allow a device you trust, list its address in `LIVE_TV_TRUSTED_HOSTS` in `.env` (e.g. `LIVE_TV_TRUSTED_HOSTS=192.168.1.20`) and restart the backend.

A playlist added on the page is used instead of `LIVE_TV_M3U_URL`. **Remove** forgets it (the `.env` setting is used again, if there is one). The programme guide is still set with `LIVE_TV_XMLTV_URL` below.

## Setting it up with the `.env` file

Open (or create) the `.env` file next to `docker-compose.yml` and add:

```
LIVE_TV_M3U_URL=https://your-provider.example/playlist.m3u
LIVE_TV_XMLTV_URL=https://your-provider.example/guide.xml
```

Each value can be one of these:

- **A web address** (`http://` or `https://`), like above.
- **A file in this folder.** Put the file here, then use its path inside the container: `LIVE_TV_M3U_URL=/livetv/my-channels.m3u` (or `file:///livetv/my-channels.m3u`).
- **A file in your media folder:** `/media/...`.

For safety, files anywhere else are refused. Your own files in this folder are never saved to git (only this README and the two samples are).

Then restart the backend:

```bash
docker compose up -d backend
```

Restart the backend (`docker compose up -d backend`), open the web page and go to **Live TV**: the channels and guide load by themselves a moment after the backend starts, and refresh every hour; to change that, set `GUIDE_REFRESH_SECONDS` in `.env` (in seconds; the minimum is 60).

## Base64-wrapped playlists

If your playlist file is one block of Base64 text (instead of plain `#EXTM3U`
lines), the backend unwraps it automatically on refresh — as long as decoding
produces a normal M3U. That is only Base64 decoding, not unlocking a password
or encrypted file.

## Trying it without a provider

The samples show what the files look like:

```
LIVE_TV_M3U_URL=/livetv/sample.m3u
LIVE_TV_XMLTV_URL=/livetv/sample.xmltv
```

"Demo One" plays a public test video. "Demo Two" is deliberately offline, so you can see what a channel error looks like. The sample guide's times are fixed, so they only show as Now/Next on 1 January 2027.

## If something goes wrong

See "Live TV" in `docs/troubleshooting.md`. The backend log says what went wrong (for example "timed out" or "file not found"): `docker compose logs backend | grep "Live TV"`.
