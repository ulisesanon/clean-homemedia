"""Posters, descriptions, years, cast, ratings and trailers from TMDB.

TMDB (themoviedb.org) is a free movie and TV database. To use it, create a
free account there, ask for an API key (Settings -> API), and put it in the
.env file next to docker-compose.yml:

    TMDB_API_KEY=your-key        (the "API Read Access Token" or the shorter "API Key")

Without a key, everything still works: titles come from file names and
cards show a coloured placeholder instead of a poster.

How it works: after each library scan, a background worker looks up the
videos that don't have details yet, a batch at a time (so a big first run
never holds up noticing new files):
  - movies: by title (and year, if the file name has one);
  - episodes: their show once (by show name), then each season once, which
    gives every episode's own name and description.
The details are saved in the catalog, so each video is looked up only once.
A failed lookup (TMDB unreachable) is retried after 6 hours; "not found"
after a week (in case TMDB adds it, or the file is renamed).

Posters are downloaded once and kept on this server (images.py), so browsing
stays fast and works offline; the browser never contacts TMDB itself.
"""

import asyncio
import logging
import os
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

import anyio
import httpx
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app import library
from app.db import SessionLocal
from app.models import MediaItem

logger = logging.getLogger("uvicorn.error")

TMDB_API_KEY = os.environ.get("TMDB_API_KEY", "").strip()
TMDB_BASE_URL = os.environ.get("TMDB_BASE_URL", "https://api.themoviedb.org/3").rstrip("/")
TMDB_LANGUAGE = os.environ.get("TMDB_LANGUAGE", "en-US").strip() or "en-US"
# Which country's age ratings to use (PG-13, TV-MA... are US ratings).
TMDB_REGION = os.environ.get("TMDB_REGION", "US").strip().upper() or "US"

TIMEOUTS = httpx.Timeout(connect=5.0, read=15.0, write=10.0, pool=5.0)
BATCH_SIZE = 50
RETRY_ERRORS_AFTER = timedelta(hours=6)
RETRY_NOT_FOUND_AFTER = timedelta(days=7)
CAST_LIMIT = 10


def configured() -> bool:
    return bool(TMDB_API_KEY)


class TmdbError(Exception):
    """TMDB couldn't be reached or answered with an error."""


class Tmdb:
    """A small TMDB client (one per batch of lookups)."""

    def __init__(self) -> None:
        headers = {"Accept": "application/json"}
        self._params = {"language": TMDB_LANGUAGE}
        # The long "read access token" goes in a header; the short key in the address.
        if TMDB_API_KEY.startswith("eyJ"):
            headers["Authorization"] = f"Bearer {TMDB_API_KEY}"
        else:
            self._params["api_key"] = TMDB_API_KEY
        self._client = httpx.Client(base_url=TMDB_BASE_URL, headers=headers, timeout=TIMEOUTS)

    def __enter__(self) -> "Tmdb":
        return self

    def __exit__(self, *_exc) -> None:
        self._client.close()

    def get(self, path: str, **params) -> dict:
        try:
            response = self._client.get(path, params={**self._params, **params})
        except httpx.HTTPError as error:
            raise TmdbError(f"couldn't reach TMDB ({type(error).__name__})") from error
        if response.status_code == 404:
            return {}
        if response.status_code == 401:
            raise TmdbError("TMDB refused the key (check TMDB_API_KEY)")
        if response.status_code >= 400:
            raise TmdbError(f"TMDB answered HTTP {response.status_code}")
        try:
            return response.json()
        except ValueError as error:
            raise TmdbError("TMDB sent something that isn't JSON") from error

    # -- searching ----------------------------------------------------------

    def search(self, kind: str, title: str, year: int | None) -> dict | None:
        """The best match for a movie ("movie") or show ("tv"), or None."""
        year_param = {"year": year} if kind == "movie" else {"first_air_date_year": year}
        results = []
        if year:
            results = self.get(f"/search/{kind}", query=title, **year_param).get("results") or []
        if not results:
            results = self.get(f"/search/{kind}", query=title).get("results") or []
        return results[0] if results else None

    def search_multi(self, query: str) -> list[dict]:
        """Movies and shows matching what someone typed (for the search bar)."""
        results = self.get("/search/multi", query=query, include_adult="false").get("results") or []
        return [r for r in results if r.get("media_type") in ("movie", "tv")]

    # -- details ------------------------------------------------------------

    def movie(self, tmdb_id: int) -> dict:
        return self.get(f"/movie/{tmdb_id}", append_to_response="credits,videos,release_dates")

    def show(self, tmdb_id: int) -> dict:
        return self.get(f"/tv/{tmdb_id}", append_to_response="credits,videos,content_ratings,external_ids")

    def season(self, tmdb_id: int, season: int) -> dict:
        return self.get(f"/tv/{tmdb_id}/season/{season}")


# ---------------------------------------------------------------------------
# Turning TMDB's answers into catalog fields
# ---------------------------------------------------------------------------


def _year(date: str | None) -> int | None:
    return int(date[:4]) if date and len(date) >= 4 and date[:4].isdigit() else None


def _trailer(details: dict) -> str | None:
    videos = [v for v in (details.get("videos") or {}).get("results") or [] if v.get("site") == "YouTube"]
    videos.sort(key=lambda v: (v.get("type") != "Trailer", not v.get("official")))
    return videos[0]["key"][:64] if videos and videos[0].get("key") else None


def _cast(details: dict) -> list[str]:
    return [c["name"] for c in (details.get("credits") or {}).get("cast") or [] if c.get("name")][:CAST_LIMIT]


def _movie_certification(details: dict) -> str | None:
    for country in (details.get("release_dates") or {}).get("results") or []:
        if country.get("iso_3166_1") == TMDB_REGION:
            for release in country.get("release_dates") or []:
                if release.get("certification"):
                    return release["certification"].strip().upper()[:16]
    return None


def _show_certification(details: dict) -> str | None:
    for country in (details.get("content_ratings") or {}).get("results") or []:
        if country.get("iso_3166_1") == TMDB_REGION and country.get("rating"):
            return country["rating"].strip().upper()[:16]
    return None


def movie_fields(details: dict) -> dict:
    return {
        "tmdb_id": details["id"],
        "tmdb_type": "movie",
        "metadata_title": (details.get("title") or "")[:512] or None,
        "episode_title": None,
        "overview": details.get("overview") or None,
        "poster_path": details.get("poster_path"),
        "backdrop_path": details.get("backdrop_path"),
        "genres": [g["name"] for g in details.get("genres") or [] if g.get("name")],
        "cast_names": _cast(details),
        "rating": details.get("vote_average") or None,
        "certification": _movie_certification(details),
        "trailer_key": _trailer(details),
        "release_year": _year(details.get("release_date")),
    }


def show_fields(details: dict, episode: dict | None) -> dict:
    episode = episode or {}
    return {
        "tmdb_id": details["id"],
        "tmdb_type": "tv",
        "metadata_title": (details.get("name") or "")[:512] or None,
        "episode_title": (episode.get("name") or "")[:512] or None,
        "overview": episode.get("overview") or details.get("overview") or None,
        "poster_path": details.get("poster_path"),
        "backdrop_path": episode.get("still_path") or details.get("backdrop_path"),
        "genres": [g["name"] for g in details.get("genres") or [] if g.get("name")],
        "cast_names": _cast(details),
        "rating": details.get("vote_average") or None,
        "certification": _show_certification(details),
        "trailer_key": _trailer(details),
        "release_year": _year(details.get("first_air_date")),
    }


# ---------------------------------------------------------------------------
# The background worker
# ---------------------------------------------------------------------------


@dataclass
class _ShowCache:
    """Shows and seasons already looked up in this run (each fetched once)."""

    shows: dict[tuple[str, int | None], dict | None] = field(default_factory=dict)
    seasons: dict[tuple[int, int], dict] = field(default_factory=dict)


def _needs_details(now: datetime):
    return or_(
        MediaItem.metadata_status.is_(None),
        (MediaItem.metadata_status == "error") & (MediaItem.metadata_checked_at < now - RETRY_ERRORS_AFTER),
        (MediaItem.metadata_status == "not_found") & (MediaItem.metadata_checked_at < now - RETRY_NOT_FOUND_AFTER),
    )


def _lookup(tmdb: Tmdb, cache: _ShowCache, item: MediaItem) -> dict | None:
    """TMDB details for one video, or None if TMDB doesn't know it."""
    if item.media_type == "episode" and item.show_title:
        key = (item.show_title.casefold(), item.year)
        if key not in cache.shows:
            match = tmdb.search("tv", item.show_title, item.year)
            cache.shows[key] = tmdb.show(match["id"]) if match else None
        show = cache.shows[key]
        if not show:
            return None
        episode = None
        if item.season_number is not None:
            season_key = (show["id"], item.season_number)
            if season_key not in cache.seasons:
                cache.seasons[season_key] = tmdb.season(show["id"], item.season_number)
            episode = next(
                (
                    e
                    for e in cache.seasons[season_key].get("episodes") or []
                    if e.get("episode_number") == item.episode_number
                ),
                None,
            )
        return show_fields(show, episode)
    match = tmdb.search("movie", item.title, item.year)
    return movie_fields(tmdb.movie(match["id"])) if match else None


def enrich_batch(db: Session) -> int:
    """Look up one batch of videos without details. Returns how many were handled."""
    now = datetime.now(UTC)
    items = list(db.scalars(select(MediaItem).where(_needs_details(now)).order_by(MediaItem.id).limit(BATCH_SIZE)))
    if not items:
        return 0
    cache = _ShowCache()
    with Tmdb() as tmdb:
        for item in items:
            try:
                fields = _lookup(tmdb, cache, item)
            except TmdbError as error:
                item.metadata_status, item.metadata_checked_at = "error", now
                logger.warning("Metadata: %s; will retry later", error)
                db.commit()
                # 0 ends this round (see run): no hammering TMDB while it's
                # down. The rest are tried after the next scan.
                return 0
            except (KeyError, TypeError, ValueError):
                logger.warning("Metadata: unexpected answer for %s", item.file_path)
                fields = None
            if fields is None:
                item.metadata_status = "not_found"
            else:
                release_year = fields.pop("release_year")
                for key, value in fields.items():
                    setattr(item, key, value)
                item.year = item.year or release_year
                item.metadata_status = "matched"
            item.metadata_checked_at = now
    db.commit()
    # Keep the posters on this server, so browsing works without the internet.
    from app.images import prefetch

    prefetch(sorted({item.poster_path for item in items if item.poster_path}))
    return len(items)


_wake = asyncio.Event()


def wake(_summary: dict | None = None) -> None:
    """Ask the worker to look for videos without details (called after each scan)."""
    _wake.set()


async def run() -> None:
    """Keep filling in details, a batch at a time (call once at startup)."""
    if not configured():
        logger.info("Metadata: TMDB_API_KEY isn't set; posters and details are off")
        return
    loop = asyncio.get_running_loop()
    library.after_scan(lambda summary: loop.call_soon_threadsafe(wake, summary))
    while True:
        try:
            while True:
                handled = await anyio.to_thread.run_sync(_batch_in_session)
                if handled:
                    library.status["generation"] += 1  # the page reloads the list
                    # Requested titles that just got matched become "available".
                    from app.media_requests import mark_available

                    await anyio.to_thread.run_sync(mark_available)
                if handled < BATCH_SIZE:
                    break
        except Exception:
            logger.exception("Metadata: a batch failed; will try again later")
        _wake.clear()
        with anyio.move_on_after(RETRY_ERRORS_AFTER.total_seconds()):
            await _wake.wait()


def _batch_in_session() -> int:
    with SessionLocal() as db:
        return enrich_batch(db)
