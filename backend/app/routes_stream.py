"""Playing videos: the file as it is, or converted to HLS (see streamer.py).

- GET  /api/stream/{id}/direct                Play a video file as it is (supports seeking).
- POST /api/stream/{id}/hls                   Convert a video to HLS so any browser can play it.
- GET  /api/stream/{id}/hls/index.m3u8        Redirects to the current conversion's playlist.
- GET  /api/stream/{id}/hls/{segment_name}    One segment of the current conversion (older links).
- GET  /api/stream/{id}/hls/{version}/{file}  A playlist or segment of one specific conversion.
"""

import re
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, Header, Query
from fastapi.responses import FileResponse, RedirectResponse, Response
from sqlalchemy.orm import Session

from app import streamer
from app.db import get_db
from app.deps import MediaId, User, check_viewable, viewable_item
from app.responses import ClosingStreamingResponse

router = APIRouter()


@router.get("/api/stream/{media_id}/direct")
def stream_direct(
    media_id: MediaId,
    user: User,
    range_header: str | None = Header(default=None, alias="Range"),
    db: Session = Depends(get_db),
) -> Response:
    """Send a video file as it is, whole or one piece at a time.

    Without a "Range" header the whole file is sent (status 200). With one,
    such as "bytes=0-1023", only those bytes are sent (status 206 "Partial
    Content"); that's how the player seeks. A request for bytes that don't
    exist gets status 416 "Range Not Satisfiable".
    """
    viewable_item(db, user, media_id)
    _item, path = streamer.get_media_file(db, media_id)
    # Hand the database connection back before the video starts. FastAPI only
    # closes this request's session once the whole response has been sent,
    # which for a film is when it ends: 15 viewers (the pool's size) then
    # froze every other request (measured: the library list failed after a
    # 30 s wait). Nothing below needs the database.
    db.close()
    file_size = path.stat().st_size
    headers = {
        "Accept-Ranges": "bytes",
        # "inline" = play in the browser instead of downloading.
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(path.name)}",
    }

    try:
        byte_range = streamer.parse_range(range_header, file_size)
    except streamer.RangeNotSatisfiable:
        return Response(
            status_code=416,
            headers={"Content-Range": f"bytes */{file_size}", "Accept-Ranges": "bytes"},
        )

    if byte_range is None:
        start, length, status = 0, file_size, 200
    else:
        start, length, status = byte_range.start, byte_range.length, 206
        headers["Content-Range"] = f"bytes {byte_range.start}-{byte_range.end}/{file_size}"
    headers["Content-Length"] = str(length)

    return ClosingStreamingResponse(
        streamer.iter_file(path, start, length),
        status_code=status,
        media_type=streamer.media_type_for(path),
        headers=headers,
    )


@router.post("/api/stream/{media_id}/hls")
def prepare_hls(
    media_id: MediaId,
    user: User,
    audio: Annotated[int, Query(ge=0, le=99, description="Audio track (0 = first)")] = 0,
    quality: Annotated[
        Literal["original", "1080", "720", "480"], Query(description="Largest picture height")
    ] = "original",
    db: Session = Depends(get_db),
) -> dict:
    """Convert a video to HLS (if not already done) and say when playback can start.

    The first time, this answers once the first few seconds are converted;
    the rest converts while you watch ("converting": true, the playlist
    grows). After that, the saved copy in the cache is reused. 409 = still
    starting, ask again in a few seconds.
    """
    viewable_item(db, user, media_id)
    profile = streamer.Profile(audio=audio, height=None if quality == "original" else int(quality))
    return streamer.prepare_hls(db, media_id, profile)


@router.get("/api/stream/{media_id}/hls/index.m3u8")
def hls_playlist(media_id: MediaId, user: User) -> RedirectResponse:
    """The current HLS playlist for a video.

    Redirects to the current conversion's own address
    (/api/stream/{id}/hls/{version}/index.m3u8), so the player then fetches
    every segment from that same conversion, even if the video is converted
    again while it plays (see "HLS conversion versions" in streamer.py).
    """
    check_viewable(user, media_id)
    version = streamer.current_version(media_id)
    return RedirectResponse(
        f"/api/stream/{media_id}/hls/{version}/index.m3u8", status_code=307, headers={"Cache-Control": "no-cache"}
    )


@router.get("/api/stream/{media_id}/hls/{segment_name}")
def hls_segment(media_id: MediaId, segment_name: str, user: User) -> FileResponse:
    """One segment of the *current* conversion (kept for older links).

    Players use the versioned address below, which keeps working for the
    conversion they started with. Only names like "seg_000.ts" are accepted.
    """
    check_viewable(user, media_id)
    return _hls_response(streamer.hls_file(media_id, segment_name), segment_name, immutable=False)


@router.get("/api/stream/{media_id}/hls/{version}/{file_name}")
def hls_versioned_file(media_id: MediaId, version: str, file_name: str, user: User) -> FileResponse:
    """A playlist or segment of one specific conversion (version).

    A version's files never change once it's finished, so browsers may keep
    them (while it's still converting, its playlist grows). Only names like
    "index.m3u8"/"seg_000.ts" and 16-hex-character versions are accepted (see
    streamer.hls_file).
    """
    check_viewable(user, media_id)
    return _hls_response(streamer.hls_file(media_id, file_name, version), file_name, immutable=True)


def _hls_response(path, file_name: str, immutable: bool) -> FileResponse:
    # Path safety: `path` is never built from raw user input here. Both callers
    # get it from streamer.hls_file(), which (1) only accepts file names and
    # versions matching strict patterns (no slashes, no ".."), and (2) calls
    # streamer.resolve_inside(), which resolves the final path and rejects
    # anything outside this video's HLS cache folder. So the FileResponse
    # below can only serve files inside that folder.
    if immutable:
        # "no-cache" = the browser may keep a copy but must ask the server
        # before reusing it (a quick "304 Not Modified" when unchanged). That
        # way the kids' lock runs every time: on a browser shared by an adult
        # and a kid, the kid can't replay pieces the adult's viewing left in
        # the cache (found by a Greptile review). "private": never in a shared cache.
        headers = {"Cache-Control": "private, no-cache"}
    else:
        # The current conversion can be replaced, so always check again.
        headers = {"Cache-Control": "no-cache"}
    if file_name == "index.m3u8":
        # Playlists are tiny. While a video is still converting, its playlist
        # grows (an HLS "EVENT" playlist), and players start such playlists
        # at the newest part, as for live TV. EXT-X-START tells them to start
        # at the beginning instead.
        text = path.read_text(errors="replace")
        if "#EXT-X-START" not in text:
            text = text.replace("#EXTM3U\n", "#EXTM3U\n#EXT-X-START:TIME-OFFSET=0,PRECISE=YES\n", 1)
        # The first segments are 2 s (streamer.HLS_FIRST_SEGMENT_SECONDS), so
        # FFmpeg's first playlists say TARGETDURATION 2 and later ones 4. HLS
        # requires it to stay the same (RFC 8216), so report at least 4 from
        # the start (CodeRabbit review).
        text = re.sub(
            r"^#EXT-X-TARGETDURATION:(\d+)$",
            lambda m: f"#EXT-X-TARGETDURATION:{max(int(m.group(1)), streamer.HLS_SEGMENT_SECONDS)}",
            text,
            count=1,
            flags=re.MULTILINE,
        )
        return Response(text, media_type="application/vnd.apple.mpegurl", headers=headers)
    # Safe: `path` was already validated by streamer.hls_file() (see above).
    return FileResponse(path, media_type="video/mp2t", headers=headers)
