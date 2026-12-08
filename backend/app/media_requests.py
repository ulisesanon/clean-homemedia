"""Search, and "Request title": asking Radarr (movies) or Sonarr (shows) to get something.

The search bar looks in two places:
  1. your library (titles, show names, and TMDB titles if known);
  2. TMDB, the movie and TV database (if TMDB_API_KEY is set), for titles
     you don't have yet. Each of those comes back marked "in your library",
     "requested" (with how it's going), or neither, in which case the page
     shows a "Request title" button.

Requesting hands the title to your download app:
  - movies go to Radarr, shows to Sonarr (apps you run yourself; set
    RADARR_URL + RADARR_API_KEY and SONARR_URL + SONARR_API_KEY in .env,
    the keys are in each app under Settings -> General);
  - the app adds it, picks your first root folder and quality profile
    (or the ones named in RADARR_ROOT_FOLDER / RADARR_QUALITY_PROFILE etc.),
    and starts searching for it straight away.
When the downloaded file lands in the media folder, the library notices it
by itself, and the request is marked "available".

Without Radarr/Sonarr, requests are still saved ("pending") so you can see
what people asked for; they're sent if you request them again once a
download app is connected.

For this to work the download app must save into the same folder this
server reads (MEDIA_HOST_PATH in docker-compose.yml); see docs/install-windows.md or docs/install-linux.md.
"""

import logging
import os
from datetime import UTC, datetime
from urllib.parse import urlsplit

import httpx
from sqlalchemy import and_, exists, func, or_, select, update
from sqlalchemy.orm import Session

from app import auth, metadata
from app.auth import CurrentUser
from app.livetv import redact
from app.models import HiddenItem, MediaItem, MediaRequest

logger = logging.getLogger("uvicorn.error")

TIMEOUTS = httpx.Timeout(connect=5.0, read=20.0, write=10.0, pool=5.0)
SEARCH_LIMIT = 20


class RequestError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code
        self.message = message


# ---------------------------------------------------------------------------
# Radarr and Sonarr
# ---------------------------------------------------------------------------


class Downloader:
    """Radarr or Sonarr: both have the same kind of API (v3), with an X-Api-Key header."""

    def __init__(self, name: str, prefix: str) -> None:
        self.name = name
        self.url = os.environ.get(f"{prefix}_URL", "").strip().rstrip("/")
        self.key = os.environ.get(f"{prefix}_API_KEY", "").strip()
        self.root_folder = os.environ.get(f"{prefix}_ROOT_FOLDER", "").strip()
        self.quality_profile = os.environ.get(f"{prefix}_QUALITY_PROFILE", "").strip()

    @property
    def configured(self) -> bool:
        return bool(self.url and self.key) and urlsplit(self.url).scheme in ("http", "https")

    def _call(self, client: httpx.Client, method: str, path: str, **kwargs) -> httpx.Response:
        try:
            return client.request(method, f"{self.url}/api/v3{path}", headers={"X-Api-Key": self.key}, **kwargs)
        except httpx.TimeoutException as error:
            raise RequestError(504, f"{self.name} didn't answer in time ({redact(self.url)}).") from error
        except httpx.HTTPError as error:
            raise RequestError(502, f"Couldn't reach {self.name} at {redact(self.url)}.") from error

    def _json(self, client: httpx.Client, path: str, **params):
        response = self._call(client, "GET", path, params=params)
        if response.status_code == 401:
            raise RequestError(502, f"{self.name} refused the API key (check {self.name.upper()}_API_KEY).")
        if response.status_code >= 400:
            raise RequestError(502, f"{self.name} answered HTTP {response.status_code} for {path}.")
        return response.json()

    def _settings(self, client: httpx.Client) -> dict:
        """The root folder and quality profile to use (named in .env, or the first ones)."""
        folders = self._json(client, "/rootfolder")
        profiles = self._json(client, "/qualityprofile")
        if not folders or not profiles:
            raise RequestError(502, f"{self.name} has no root folder or quality profile set up yet.")
        folder = next((f for f in folders if f.get("path") == self.root_folder), folders[0])
        profile = next(
            (p for p in profiles if self.quality_profile in (str(p.get("id")), p.get("name"))),
            profiles[0],
        )
        return {"rootFolderPath": folder["path"], "qualityProfileId": profile["id"]}

    def add(self, lookup_path: str, lookup_params: dict, add_path: str, extra: dict) -> str:
        """Look the title up in the app, then add it with "search now" on. Returns a status note."""
        with httpx.Client(timeout=TIMEOUTS) as client:
            found = self._json(client, lookup_path, **lookup_params)
            resource = found[0] if isinstance(found, list) else found
            if not resource:
                raise RequestError(404, f"{self.name} couldn't find this title.")
            body = {**resource, **self._settings(client), "monitored": True, **extra}
            response = self._call(client, "POST", add_path, json=body)
        if response.status_code in (200, 201):
            return f"Sent to {self.name}; it's searching for it now."
        text = response.text[:500].lower()
        if response.status_code == 400 and ("already" in text or "exists" in text):
            return f"{self.name} already has it; it will download when available."
        raise RequestError(502, f"{self.name} refused the request (HTTP {response.status_code}).")


radarr = Downloader("Radarr", "RADARR")
sonarr = Downloader("Sonarr", "SONARR")


def downloaders_status() -> dict:
    return {
        "tmdb": metadata.configured(),
        "radarr": radarr.configured,
        "sonarr": sonarr.configured,
    }


def _send(details: dict, media_type: str) -> tuple[str, str]:
    """Hand a title to Radarr/Sonarr. Returns (status, note)."""
    if media_type == "movie":
        if not radarr.configured:
            return "pending", "Saved. Connect Radarr (RADARR_URL, RADARR_API_KEY) to download movies automatically."
        note = radarr.add(
            "/movie/lookup/tmdb",
            {"tmdbId": details["id"]},
            "/movie",
            {"minimumAvailability": "released", "addOptions": {"searchForMovie": True}},
        )
        return "sent", note
    if not sonarr.configured:
        return "pending", "Saved. Connect Sonarr (SONARR_URL, SONARR_API_KEY) to download shows automatically."
    tvdb_id = (details.get("external_ids") or {}).get("tvdb_id")
    if not tvdb_id:
        raise RequestError(404, "This show has no TVDB id, which Sonarr needs to find it.")
    note = sonarr.add(
        "/series/lookup",
        {"term": f"tvdb:{tvdb_id}"},
        "/series",
        {"seasonFolder": True, "addOptions": {"monitor": "all", "searchForMissingEpisodes": True}},
    )
    return "sent", note


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


def _year(date: str | None) -> int | None:
    return int(date[:4]) if date and date[:4].isdigit() else None


def search(db: Session, user: CurrentUser, query: str, *, admin_unlocked: bool = False) -> dict:
    """Library matches, plus TMDB titles (adults, or kids with Admin search unlocked)."""
    text = query.strip()
    pattern = "%" + text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
    matches = select(MediaItem).where(
        or_(
            MediaItem.title.ilike(pattern, escape="\\"),
            MediaItem.metadata_title.ilike(pattern, escape="\\"),
            MediaItem.show_title.ilike(pattern, escape="\\"),
        ),
        ~exists().where(and_(HiddenItem.media_id == MediaItem.id, HiddenItem.user_id == user.id)),
        MediaItem.missing_since.is_(None),
    )
    # Kids without Admin search stay on their rating filter. With unlock, search
    # may look across the whole library (and TMDB) so a parent can find titles.
    allowed = None if admin_unlocked else auth.allowed_certifications(user)
    if allowed is not None:
        matches = matches.where(MediaItem.certification.in_(allowed))
    library_results = []
    seen_shows = set()
    for item in db.scalars(matches.order_by(func.lower(MediaItem.title)).limit(200)):
        if item.media_type == "episode" and item.show_title:
            # "Mad Men" and "mad men" are one show. A TMDB id joins them even
            # when the folder names don't match exactly.
            identity = (
                ("tmdb", item.tmdb_id)
                if item.tmdb_id and item.tmdb_type == "tv"
                else ("name", item.show_title.casefold())
            )
            if identity in seen_shows:
                continue
            seen_shows.add(identity)
            library_results.append(
                {
                    "kind": "show",
                    # The page's key for the show (showGroupKey in lib/library.ts):
                    # two shows with one title (two "The Office"s) open the right one.
                    "show_key": f"tmdb:{item.tmdb_id}"
                    if identity[0] == "tmdb"
                    else "name:" + " ".join(item.show_title.lower().split()),
                    "show_title": item.metadata_title or item.show_title,
                    "title": item.metadata_title or item.show_title,
                }
            )
        else:
            library_results.append({"kind": "movie", "media_id": item.id, "title": item.metadata_title or item.title})
        if len(library_results) >= SEARCH_LIMIT:
            break

    online = []
    online_error = None
    can_request = (not user.is_kid) or admin_unlocked
    if metadata.configured() and can_request:
        try:
            with metadata.Tmdb() as tmdb:
                online = tmdb.search_multi(text)[:SEARCH_LIMIT]
        except metadata.TmdbError as error:
            online_error = str(error)
    return {
        "library": library_results,
        "online": _online_entries(db, online),
        "online_error": online_error,
        "can_request": can_request,
        **downloaders_status(),
    }


def _online_entries(db: Session, results: list[dict]) -> list[dict]:
    """TMDB search results, each marked with whether it's in the library or already requested.

    Three queries for the whole list (not two or three per result): with a
    big library the title comparison reads every row, so it runs once.
    """
    if not results:
        return []
    ids = {result["id"] for result in results}
    # A video whose file is missing doesn't count as "in the library": it can be requested again.
    present = MediaItem.missing_since.is_(None)
    matched = set(
        db.execute(select(MediaItem.tmdb_id, MediaItem.tmdb_type).where(MediaItem.tmdb_id.in_(ids), present).distinct())
    )
    # Movies not matched to TMDB yet (no details fetched) are compared by title and year.
    titles = {_title(result).lower() for result in results if result["media_type"] == "movie"}
    unmatched_movies: dict[str, set[int | None]] = {}
    if titles:
        rows = db.execute(
            select(func.lower(MediaItem.title), MediaItem.year).where(
                MediaItem.tmdb_id.is_(None), present, func.lower(MediaItem.title).in_(titles)
            )
        )
        for title, year in rows:
            unmatched_movies.setdefault(title, set()).add(year)
    requests = {
        (row.tmdb_id, row.media_type): row
        for row in db.scalars(select(MediaRequest).where(MediaRequest.tmdb_id.in_(ids)))
    }

    entries = []
    for result in results:
        media_type = result["media_type"]
        title = _title(result)
        year = _year(result.get("release_date") or result.get("first_air_date"))
        in_library = (result["id"], media_type) in matched
        if not in_library and media_type == "movie":
            years = unmatched_movies.get(title.lower(), set())
            in_library = None in years or year in years
        request = requests.get((result["id"], media_type))
        entries.append(
            {
                "tmdb_id": result["id"],
                "media_type": media_type,
                "title": title,
                "year": year,
                "overview": result.get("overview") or None,
                "poster_path": result.get("poster_path"),
                "in_library": in_library,
                "request": _request_dict(request) if request else None,
            }
        )
    return entries


def _title(result: dict) -> str:
    return result.get("title") or result.get("name") or "Untitled"


# ---------------------------------------------------------------------------
# Requests
# ---------------------------------------------------------------------------


def _request_dict(row: MediaRequest) -> dict:
    return {
        "id": row.id,
        "tmdb_id": row.tmdb_id,
        "media_type": row.media_type,
        "title": row.title,
        "year": row.year,
        "poster_path": row.poster_path,
        "status": row.status,
        "detail": row.detail,
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }


def list_requests(db: Session) -> list[dict]:
    rows = db.scalars(select(MediaRequest).order_by(MediaRequest.created_at.desc()).limit(200))
    return [_request_dict(r) for r in rows]


def request_title(
    db: Session, user: CurrentUser, tmdb_id: int, media_type: str, *, admin_unlocked: bool = False
) -> dict:
    """Ask for a movie or show. Asking again retries a failed or pending request."""
    if user.is_kid and not admin_unlocked:
        raise RequestError(403, "Kids' profiles can't request titles without Admin search.")
    if not metadata.configured():
        raise RequestError(409, "Requests need TMDB to identify titles: set TMDB_API_KEY in .env.")
    existing = db.scalar(
        select(MediaRequest).where(MediaRequest.tmdb_id == tmdb_id, MediaRequest.media_type == media_type)
    )
    if existing and existing.status in ("sent", "available"):
        return _request_dict(existing)
    in_library = select(MediaItem.id).where(
        MediaItem.tmdb_id == tmdb_id, MediaItem.tmdb_type == media_type, MediaItem.missing_since.is_(None)
    )
    if db.scalar(in_library.limit(1)):
        raise RequestError(409, "That's already in the library.")
    try:
        with metadata.Tmdb() as tmdb:
            details = tmdb.movie(tmdb_id) if media_type == "movie" else tmdb.show(tmdb_id)
    except metadata.TmdbError as error:
        raise RequestError(502, str(error)) from error
    if not details.get("id"):
        raise RequestError(404, "TMDB doesn't know that title.")
    try:
        status, note = _send(details, media_type)
    except RequestError as error:
        status, note = "failed", error.message
    now = datetime.now(UTC)
    row = existing or MediaRequest(tmdb_id=tmdb_id, media_type=media_type, requested_by=user.id, created_at=now)
    row.title = (details.get("title") or details.get("name") or "Untitled")[:512]
    row.year = _year(details.get("release_date") or details.get("first_air_date"))
    row.poster_path = details.get("poster_path")
    row.status, row.detail, row.updated_at = status, note, now
    if existing is None:
        db.add(row)
    db.commit()
    logger.info("Request: %s %r -> %s", media_type, row.title, status)
    return _request_dict(row)


def mark_available(_summary: dict | None = None) -> None:
    """Requests whose title is now in the library become "available" (run after scans/lookups)."""
    from app.db import SessionLocal

    with SessionLocal() as db:
        arrived = exists().where(
            and_(
                MediaItem.tmdb_id == MediaRequest.tmdb_id,
                MediaItem.tmdb_type == MediaRequest.media_type,
                MediaItem.missing_since.is_(None),
            )
        )
        db.execute(
            update(MediaRequest)
            .where(MediaRequest.status != "available", arrived)
            .values(status="available", detail="It's in the library.", updated_at=datetime.now(UTC))
        )
        db.commit()
