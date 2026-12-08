"""What the media catalog looks like in the database.

Tables:
- "media_items": one row per video file. The scanner (indexer.py) fills
  these in; the web page reads them through GET /api/media.
- "watch_progress": where you stopped in each video, so playback can
  resume there. Saved by the player through PUT /api/progress/{id}.
- "watch_history": one row each time a person finishes a video (so a
  rewatch doesn't erase that you've seen it). Written by progress.py.
- "live_channels": the Live TV channels from your M3U playlist.
- "program_guide": what's on each channel and when, from your XMLTV guide.
  Both are filled in by livetv.py (POST /api/livetv/refresh).
- "live_tv_playlist": the channel playlist chosen on the Live TV page (a
  link or an uploaded file), at most one row (livetv.py).
- "watch_party_rooms": a shared viewing of one video, with its playback state
  (where it is, playing or paused), so everyone in the room stays in step.
- "watch_party_members": who is in each room. Both are managed by
  watchparty.py (/api/watchparty/...).
- "users" and "user_sessions": the people who can sign in, and their
  sign-ins (auth.py). "hidden_items": videos a person chose to hide.
- "media_requests": titles someone asked to be downloaded (media_requests.py).
- "sign_in_failures": recent wrong PINs, passwords and setup codes, so
  lockouts survive a restart and repeated ones last longer (auth.py).

All timestamps are stored with their time zone, and the server always writes
them in UTC.
"""

from datetime import datetime

from sqlalchemy import (
    JSON,
    BigInteger,
    Boolean,
    DateTime,
    ForeignKey,
    Index,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Shared starting point for every table definition."""


class MediaItem(Base):
    __tablename__ = "media_items"

    # A number the database gives each row automatically.
    id: Mapped[int] = mapped_column(primary_key=True)

    # Where the file is, relative to the media folder (for example
    # "Movies/Big Buck Bunny.mp4"). "unique" means each file appears only
    # once: re-scanning updates its row instead of adding a duplicate.
    file_path: Mapped[str] = mapped_column(String(1024), unique=True, index=True)

    # A readable name made from the file name.
    title: Mapped[str] = mapped_column(String(512))

    # The file's container type as FFmpeg reports it (for example "mov,mp4,...").
    container_format: Mapped[str | None] = mapped_column(String(128))

    # Facts read from the file by ffprobe. Any of these can be empty, for
    # example a video with no sound has no audio codec.
    duration_seconds: Mapped[float | None]
    video_codec: Mapped[str | None] = mapped_column(String(64))
    audio_codec: Mapped[str | None] = mapped_column(String(64))
    width: Mapped[int | None]
    height: Mapped[int | None]

    # File size in bytes. BigInteger because video files can be larger than
    # an ordinary number column can hold (over 2 GB).
    file_size_bytes: Mapped[int] = mapped_column(BigInteger)

    # When this file was last checked by the scanner.
    last_scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    # The file's last-changed time when it was last read. If it and the size
    # are unchanged, the automatic scanner skips the file (no ffprobe needed).
    file_mtime: Mapped[float | None]
    # When the file first appeared in the library ("Recently added").
    added_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    # When the scanner last noticed the file was gone (None = it's there).
    # Missing videos are hidden but kept, with everyone's progress, for
    # indexer.MISSING_KEEP_DAYS, so an unplugged drive or a file that's being
    # replaced loses nothing; see indexer.remove_missing_files.
    missing_since: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    # Worked out from the file name and folders (see naming.py):
    # "movie" or "episode", and for episodes the show, season and episode.
    media_type: Mapped[str] = mapped_column(String(16), default="movie", server_default="movie")
    show_title: Mapped[str | None] = mapped_column(String(512), index=True)
    season_number: Mapped[int | None]
    episode_number: Mapped[int | None]
    year: Mapped[int | None]

    # Read from the file by ffprobe: chapters [{title, start, end}], and the
    # subtitle and audio tracks [{index, language, title, ...}].
    chapters: Mapped[list | None] = mapped_column(JSON)
    subtitle_tracks: Mapped[list | None] = mapped_column(JSON)
    audio_tracks: Mapped[list | None] = mapped_column(JSON)

    # Details from TMDB (themoviedb.org), if a TMDB key is set (metadata.py).
    # For an episode, most of these describe its show.
    tmdb_id: Mapped[int | None] = mapped_column(index=True)
    tmdb_type: Mapped[str | None] = mapped_column(String(8))  # "movie" or "tv"
    metadata_title: Mapped[str | None] = mapped_column(String(512))
    episode_title: Mapped[str | None] = mapped_column(String(512))
    overview: Mapped[str | None] = mapped_column(Text)
    poster_path: Mapped[str | None] = mapped_column(String(255))
    backdrop_path: Mapped[str | None] = mapped_column(String(255))
    genres: Mapped[list | None] = mapped_column(JSON)
    cast_names: Mapped[list | None] = mapped_column(JSON)
    rating: Mapped[float | None]  # TMDB's average score, 0 to 10
    certification: Mapped[str | None] = mapped_column(String(16))  # e.g. "PG-13", "TV-MA"
    trailer_key: Mapped[str | None] = mapped_column(String(64))  # a YouTube video id
    # "matched", "not_found" or "error", and when it was last tried.
    metadata_status: Mapped[str | None] = mapped_column(String(16))
    metadata_checked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    @property
    def file_extension(self) -> str:
        """The file's extension in small letters, without the dot ("mp4", "mkv"; "" if none).

        The page only needs this (to decide whether the browser can play the
        file directly), so it gets this instead of the server-side path.
        """
        # Plain string work (PurePosixPath took a tenth of /api/media's time for 5,000 titles).
        name = self.file_path.rpartition("/")[2]
        stem, dot, extension = name.rpartition(".")
        return extension.lower() if dot and stem else ""


class WatchProgress(Base):
    """Where one person stopped in one video (one row per person per video)."""

    __tablename__ = "watch_progress"
    __table_args__ = (
        # At most one progress row per person per video.
        Index("uq_watch_progress_user_media", "user_id", "media_id", unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    # Which video this is about. ondelete="CASCADE" = if the video is removed
    # from the catalog, its progress rows are deleted with it automatically.
    media_id: Mapped[int] = mapped_column(ForeignKey("media_items.id", ondelete="CASCADE"), index=True)
    # Whose progress this is. (Empty only for progress saved before sign-in
    # existed; it's given to the first account when that's created.)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))

    # How far in you got, in seconds.
    position_seconds: Mapped[float]

    # The video's length, if known (used to tell when you've finished).
    duration_seconds: Mapped[float | None]

    # True once you've watched to (or very near) the end.
    completed: Mapped[bool] = mapped_column(default=False)

    # When this was last saved (by the server's clock).
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))

    # Save ordering (see progress.save_progress). Each page load of the player
    # gets a playback session number from the server (always increasing), and
    # numbers its own saves 1, 2, 3, ... The newest save stored so far:
    #   session_number: the session it came from
    #   session_seq:    its save number within that session
    session_number: Mapped[int | None] = mapped_column(BigInteger)
    session_seq: Mapped[int | None] = mapped_column(BigInteger)


class WatchHistory(Base):
    """One row each time one person finishes one video (ADR-001, Slice 3).

    watch_progress only knows "finished right now": restarting a finished film
    flips it back. This table keeps every finish, so "watched" can mean
    "finished at least once", and later features can count rewatches.
    """

    __tablename__ = "watch_history"
    __table_args__ = (Index("ix_watch_history_user_media", "user_id", "media_id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # Deleted with the person or the video (CASCADE), like watch_progress.
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    media_id: Mapped[int] = mapped_column(ForeignKey("media_items.id", ondelete="CASCADE"), index=True)
    finished_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LiveChannel(Base):
    """One Live TV channel, from the M3U playlist (see livetv.py)."""

    __tablename__ = "live_channels"

    id: Mapped[int] = mapped_column(primary_key=True)

    # What identifies this channel across refreshes, so refreshing updates it
    # instead of adding a copy: its guide id (tvg-id) if the playlist gives
    # one, otherwise a fingerprint of its stream address.
    channel_key: Mapped[str] = mapped_column(String(255), unique=True, index=True)

    name: Mapped[str] = mapped_column(String(255))
    # The id that links this channel to its programmes in the XMLTV guide.
    tvg_id: Mapped[str | None] = mapped_column(String(255), index=True)
    group_title: Mapped[str | None] = mapped_column(String(255))  # e.g. "News"
    logo_url: Mapped[str | None] = mapped_column(Text)
    # Where the live video comes from. The browser never goes there directly
    # for raw streams; the backend relays it (GET /api/livetv/stream/{id}).
    stream_url: Mapped[str] = mapped_column(Text)
    channel_number: Mapped[int | None]
    # True only when this channel was read from your own playlist file on the
    # server (LIVE_TV_M3U_URL set to a path). Only then may its host be on
    # your home network. Stored per channel, not worked out from the current
    # setting: after a page-added playlist is removed, its channels stay in
    # the database until the next playlist replaces them, and must never get
    # the exemption meant for your own file (found by a CodeRabbit review).
    from_local_file: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ProgramGuideEntry(Base):
    """One programme on one channel, from the XMLTV guide (see livetv.py)."""

    __tablename__ = "program_guide"
    __table_args__ = (
        # The same programme can't be stored twice, so refreshing the guide
        # updates entries instead of duplicating them.
        UniqueConstraint("channel_id", "start_time", "title", name="uq_program_guide_entry"),
        # Makes "what's on now and next on each channel" fast to look up.
        Index("ix_program_guide_channel_end", "channel_id", "end_time"),
    )

    # BigInteger: each guide refresh replaces programmes with new rows (new id
    # numbers), so a large guide refreshed hourly would run past an ordinary
    # number column's limit within a few years.
    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # ondelete="CASCADE": if a channel disappears from the playlist, its
    # programmes are deleted with it.
    channel_id: Mapped[int] = mapped_column(ForeignKey("live_channels.id", ondelete="CASCADE"))
    title: Mapped[str] = mapped_column(String(500))
    description: Mapped[str | None] = mapped_column(Text)
    # Always stored in UTC (converted from whatever time zone the guide uses).
    start_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    end_time: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LiveTvPlaylist(Base):
    """The channel playlist added on the Live TV page (one row at most, id 1).

    When it exists it is used instead of LIVE_TV_M3U_URL from the .env file.
    """

    __tablename__ = "live_tv_playlist"

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[str] = mapped_column(String(10))  # "url" or "file"
    # The playlist's web address. IPTV addresses usually carry the account's
    # login, so it's never sent back to the page (only a shortened form).
    url: Mapped[str | None] = mapped_column(Text)
    file_name: Mapped[str | None] = mapped_column(String(255))
    # An uploaded playlist's text, kept so the automatic refresh can read it
    # again. deferred: only loaded when it's actually read (it can be large).
    content: Mapped[str | None] = mapped_column(Text, deferred=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WatchPartyRoom(Base):
    """One watch party: a video watched together, and where playback is.

    The playback state is stored as "at updated_at, the video was at
    position_seconds, playing or paused". While playing, the current spot is
    position_seconds plus the time since updated_at (see watchparty.py), so
    the server doesn't need to save the position every second.
    """

    __tablename__ = "watch_party_rooms"

    id: Mapped[int] = mapped_column(primary_key=True)
    # The short invite code people type or share, e.g. "K7QM2D". Unique, so a
    # code always means exactly one room.
    room_code: Mapped[str] = mapped_column(String(12), unique=True, index=True)
    # The video being watched. ondelete="CASCADE": if the video leaves the
    # catalog (a scan found its file gone), its rooms go too. Without this,
    # the scan couldn't remove the video at all.
    media_id: Mapped[int] = mapped_column(ForeignKey("media_items.id", ondelete="CASCADE"), index=True)
    position_seconds: Mapped[float] = mapped_column(default=0.0)
    is_playing: Mapped[bool] = mapped_column(default=False)
    # A friendly label for whoever started the room ("Ana's room"). Optional.
    host_label: Mapped[str | None] = mapped_column(String(50))
    # Goes up by one with every playback change (play, pause, seek). Players
    # use it to ignore an older change that arrives after a newer one.
    state_version: Mapped[int] = mapped_column(BigInteger, default=0)
    # When the playback state last changed (server clock, UTC).
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class WatchPartyMember(Base):
    """Someone in a watch party (one row per person per connection)."""

    __tablename__ = "watch_party_members"

    id: Mapped[int] = mapped_column(primary_key=True)
    # ondelete="CASCADE": deleting a room removes its member list with it.
    room_id: Mapped[int] = mapped_column(ForeignKey("watch_party_rooms.id", ondelete="CASCADE"), index=True)
    # Whose member this is. Only they can reuse it or act as it (see
    # watchparty.join_room and own_member). Empty for rows made before this
    # column existed; those are pruned after an hour idle anyway.
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    display_name: Mapped[str] = mapped_column(String(50))
    # When this person was last heard from (server clock, UTC). Used to tell
    # who is still around.
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class User(Base):
    """Someone who can sign in (see auth.py)."""

    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    # Stored in lower case, so "Ana" and "ana" are the same account.
    username: Mapped[str] = mapped_column(String(50), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(50))
    # Never the PIN itself: a scrypt "hash" that can check a PIN but can't
    # be turned back into it. (Column name kept from the old password era.)
    password_hash: Mapped[str] = mapped_column(String(255))
    # Whether the tile asks for a secret (a PIN, or the old password below).
    # False = an open profile that unlocks on a tap.
    uses_pin: Mapped[bool] = mapped_column(default=True)
    # True for accounts from before PINs: password_hash still holds their old
    # password, which keeps working (and is asked for) until a PIN is set.
    password_login: Mapped[bool] = mapped_column(default=False)
    is_admin: Mapped[bool] = mapped_column(default=False)
    # Kids' lock: a kid only sees titles rated at or below max_rating_level
    # (1 = little kids, 2 = PG, 3 = PG-13 / TV-14, 4 = everything). Titles
    # without a known rating are hidden from kids.
    is_kid: Mapped[bool] = mapped_column(default=False)
    max_rating_level: Mapped[int] = mapped_column(default=4)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class UserSession(Base):
    """One signed-in browser. The browser keeps a random token in a cookie;
    only a hash of it is stored here, so a copy of the database can't be used
    to sign in."""

    __tablename__ = "user_sessions"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class KnownDevice(Base):
    """A browser that has signed in to an account before (see auth.login).

    Wrong passwords typed on a known device only slow down that device, so
    someone guessing from elsewhere can't lock the owner out. The browser
    keeps a random token in a cookie; only its hash is stored here.
    """

    __tablename__ = "known_devices"

    id: Mapped[int] = mapped_column(primary_key=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class HiddenItem(Base):
    """A video one person chose to hide from their library."""

    __tablename__ = "hidden_items"

    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    media_id: Mapped[int] = mapped_column(ForeignKey("media_items.id", ondelete="CASCADE"), primary_key=True)


class MediaRequest(Base):
    """A movie or show someone asked for (see requests.py)."""

    __tablename__ = "media_requests"
    __table_args__ = (UniqueConstraint("tmdb_id", "media_type", name="uq_media_request_title"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    tmdb_id: Mapped[int]
    media_type: Mapped[str] = mapped_column(String(8))  # "movie" or "tv"
    title: Mapped[str] = mapped_column(String(512))
    year: Mapped[int | None]
    poster_path: Mapped[str | None] = mapped_column(String(255))
    # "sent" (handed to Radarr/Sonarr), "pending" (no downloader connected
    # yet), "failed" (see detail), or "available" (it's in the library now).
    status: Mapped[str] = mapped_column(String(16))
    detail: Mapped[str | None] = mapped_column(Text)
    requested_by: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SignInFailure(Base):
    """One wrong PIN, old password or setup code (see auth._check_secret).

    Kept in the database, not in memory, so restarting the backend doesn't
    give a guesser a fresh start, and so repeated lockouts can grow longer.
    Rows older than auth.FAILURE_KEEP are deleted as new ones are added.
    """

    __tablename__ = "sign_in_failures"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    # Whose count it is: "account:<id>", "device:<id>" or "setup code:<address>".
    key: Mapped[str] = mapped_column(String(120), index=True)
    failed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
