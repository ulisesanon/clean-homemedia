# Live TV files

Live TV needs two things from your TV provider (or any IPTV source):

1. **A channel playlist** (an `.m3u` or `.m3u8` file). It lists the channels and where each one's video comes from.
2. **A programme guide** (an XMLTV file, usually `.xml`). It lists what's on and when. This one is optional: without it, channels still play, but "Now" and "Next" stay empty.

## Setting it up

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

## Trying it without a provider

The samples show what the files look like:

```
LIVE_TV_M3U_URL=/livetv/sample.m3u
LIVE_TV_XMLTV_URL=/livetv/sample.xmltv
```

"Demo One" plays a public test video. "Demo Two" is deliberately offline, so you can see what a channel error looks like. The sample guide's times are fixed, so they only show as Now/Next on 1 January 2027.

## If something goes wrong

See "Live TV" in `docs/troubleshooting.md`. The backend log says what went wrong (for example "timed out" or "file not found"): `docker compose logs backend | grep "Live TV"`.
