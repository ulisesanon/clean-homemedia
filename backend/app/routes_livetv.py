"""Live TV (Slice 2): see livetv.py for how playlists, guides and relaying work.

- POST   /api/livetv/refresh                  Reload the channel playlist (M3U) and guide (XMLTV).
- GET    /api/livetv/channels                 All channels, each with what's on now and next.
- GET    /api/livetv/guide                    Upcoming programmes (optionally ?channel_id=).
- GET    /api/livetv/stream/{channel_id}      Watch a channel (the backend relays its stream).
- GET    /api/livetv/channels/{id}/last-error Why a channel last failed to play (past minute).
- GET    /api/livetv/playlist                 Where the channel list comes from (admins).
- PUT    /api/livetv/playlist/url             Use the playlist at a web address (admins).
- PUT    /api/livetv/playlist/file            Use an uploaded playlist file (admins).
- DELETE /api/livetv/playlist                 Forget the page's playlist (admins).
"""

from typing import Annotated

import anyio
from fastapi import APIRouter, Depends, Header, HTTPException, Path, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app import livetv
from app.db import SessionLocal, get_db
from app.deps import MAX_ROW_ID, Admin, Adult
from app.models import LiveChannel
from app.responses import ClosingStreamingResponse

router = APIRouter()

# Channel ids are database row numbers, so they have the same limits as video ids.
ChannelId = Annotated[int, Path(ge=1, le=MAX_ROW_ID, description="The Live TV channel's id")]


@router.post("/api/livetv/refresh")
def livetv_refresh(_adult: Adult, db: Session = Depends(get_db)) -> dict:
    """Reload the channel playlist and programme guide. Safe to repeat.

    Always answers with a summary (even when Live TV isn't set up or a feed
    is unreachable): status, channels_count, guide_entries_count, warnings
    and errors.
    """
    return livetv.refresh(db)


@router.get("/api/livetv/channels")
def livetv_channels(_adult: Adult, db: Session = Depends(get_db)) -> dict:
    """All channels with what's on now and next, plus whether Live TV is set up.

    If Live TV has been turned off (no playlist on the page and
    LIVE_TV_M3U_URL emptied), no channels are listed; the saved ones stay in
    the database for when it's turned back on.
    """
    configured = livetv.is_configured(db)
    channels = livetv.list_channels(db) if configured["m3u_configured"] else []
    return {**configured, "channels": channels}


class PlaylistLink(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str = Field(min_length=1, max_length=2000)


@router.get("/api/livetv/playlist")
def livetv_playlist(_admin: Admin, db: Session = Depends(get_db)) -> dict:
    """Where the channel list comes from: "url"/"file" (added on the page), "env" (.env file) or "none".

    A web address is shown shortened (no login or ?query), never in full.
    """
    return livetv.playlist_info(db)


@router.put("/api/livetv/playlist/url")
def livetv_playlist_url(link: PlaylistLink, _admin: Admin, db: Session = Depends(get_db)) -> dict:
    """Use the M3U playlist at this web address. Checked first: a bad link (400) changes nothing.

    Answers with the refresh summary (like POST /api/livetv/refresh).
    """
    return livetv.set_playlist_url(db, link.url)


@router.put("/api/livetv/playlist/file")
async def livetv_playlist_file(
    request: Request,
    _admin: Admin,
    name: Annotated[str, Query(max_length=255)] = "playlist.m3u",
) -> dict:
    """Use an uploaded M3U file (sent as the request body, at most 50 MB).

    The file is kept in the database, so the automatic refresh keeps reading
    it. Answers with the refresh summary. 400 if no channels are in it.
    """
    declared = request.headers.get("content-length", "")
    if declared.isdigit() and int(declared) > livetv.MAX_UPLOAD_BYTES:
        raise HTTPException(status_code=413, detail="That file is larger than 50 MB.")
    data = bytearray()
    async for chunk in request.stream():
        data.extend(chunk)
        if len(data) > livetv.MAX_UPLOAD_BYTES:
            raise HTTPException(status_code=413, detail="That file is larger than 50 MB.")

    def save() -> dict:
        with SessionLocal() as db:
            return livetv.set_playlist_file(db, name, bytes(data))

    return await anyio.to_thread.run_sync(save)


@router.delete("/api/livetv/playlist")
def livetv_playlist_remove(_admin: Admin, db: Session = Depends(get_db)) -> dict:
    """Forget the playlist added on the page (the .env file's LIVE_TV_M3U_URL is used again, if set)."""
    return livetv.remove_playlist(db)


@router.get("/api/livetv/guide")
def livetv_guide(
    _adult: Adult,
    channel_id: Annotated[int | None, Query(ge=1, le=MAX_ROW_ID)] = None,
    hours: Annotated[int, Query(ge=1, le=168)] = 24,
    db: Session = Depends(get_db),
) -> dict:
    """Programmes that haven't ended yet (the next 24 hours unless ?hours= says otherwise)."""
    if channel_id is not None and db.get(LiveChannel, channel_id) is None:
        raise HTTPException(status_code=404, detail="No Live TV channel with that id.")
    return {"entries": livetv.list_guide(db, channel_id, hours)}


@router.get("/api/livetv/stream/{channel_id}")
async def livetv_stream(channel_id: ChannelId, _adult: Adult) -> Response:
    """Watch a channel: the backend connects to its stream and passes it along.

    404 = no such channel; 502 = the channel couldn't be reached or refused;
    504 = the channel didn't answer in time. See livetv.open_stream.
    """

    # Look the channel up in a short database session that's closed before
    # streaming starts, so a long viewing doesn't hold a connection.
    def find_stream_url() -> tuple[str, str | None] | None:
        with SessionLocal() as db:
            channel = db.get(LiveChannel, channel_id)
            if channel is None:
                return None
            return channel.stream_url, livetv.trusted_channel_host(channel, livetv.playlist_source(db))

    found = await anyio.to_thread.run_sync(find_stream_url)
    if found is None:
        raise HTTPException(status_code=404, detail="No Live TV channel with that id.")
    stream_url, channel_host = found
    try:
        opened = await livetv.open_stream(stream_url, channel_id, channel_host)
    except livetv.LiveTvError as error:
        livetv.remember_failure(channel_id, error)  # for GET .../last-error
        raise
    livetv.forget_failure(channel_id)
    return _live_response(opened)


@router.get("/api/livetv/stream/{channel_id}/relay/{token}")
async def livetv_relay(
    channel_id: ChannelId,
    token: str,
    _adult: Adult,
    range_header: str | None = Header(default=None, alias="Range"),
) -> Response:
    """One piece of an HLS channel (or a sub-playlist), fetched by the server.

    The token stands for an address from the channel's playlist (see
    livetv._rewrite_hls_playlist), so provider addresses, which often carry
    the account's login, never reach the browser. 404 for an unknown or
    expired token.
    """
    target = livetv.relay_target(channel_id, token)
    if target is None:
        raise HTTPException(status_code=404, detail="This piece of the channel has expired. Reload the channel.")
    address, channel_host = target
    if channel_host is not None:
        # The token was issued while the channel counted as your own file's.
        # Check that still holds (the playlist may have changed since), or a
        # kept token would keep the home-network exemption (CodeRabbit review).
        def still_trusted() -> bool:
            with SessionLocal() as db:
                channel = db.get(LiveChannel, channel_id)
                return (
                    channel is not None
                    and livetv.trusted_channel_host(channel, livetv.playlist_source(db)) == channel_host
                )

        if not await anyio.to_thread.run_sync(still_trusted):
            channel_host = None
    try:
        opened = await livetv.open_stream(address, channel_id, channel_host, range_header=range_header)
    except livetv.LiveTvError as error:
        livetv.remember_failure(channel_id, error)
        raise
    return _live_response(opened)


def _live_response(opened: "livetv.OpenStream") -> Response:
    # Live content changes constantly, so it must never be cached. "nosniff":
    # the browser must use the type we send, never guess another one.
    headers = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", **opened.headers}
    if opened.body is not None:
        return Response(content=opened.body, media_type=opened.media_type, headers=headers)
    return ClosingStreamingResponse(
        opened.chunks, status_code=opened.status_code, media_type=opened.media_type, headers=headers
    )


@router.get("/api/livetv/channels/{channel_id}/last-error")
def livetv_last_error(channel_id: ChannelId, _adult: Adult) -> dict:
    """Why this channel last failed to play (in the past minute), or null.

    The player asks this after a playback error, so it can explain the
    problem without connecting to the channel again (providers often allow
    only one connection at a time).
    """
    error = livetv.recent_failure(channel_id)
    if error is None:
        return {"status_code": None, "detail": None}
    return {"status_code": error.status_code, "detail": error.message}
