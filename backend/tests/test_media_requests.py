"""Search and "Request title" (media_requests.py), with fake TMDB, Radarr and Sonarr servers."""

import json
from urllib.parse import urlsplit

import httpx
import pytest

from app import media_requests, metadata
from tests.conftest import FRONTEND_ORIGIN, add_video

pytestmark = pytest.mark.usefixtures("empty_db")

HEADERS = {"Origin": FRONTEND_ORIGIN}
RADARR = "http://radarr.test:7878"
SONARR = "http://sonarr.test:8989"


class FakeServers:
    """TMDB, Radarr and Sonarr as one httpx transport.

    routes maps (host, method, path) to a JSON-able answer or an
    (status, answer) pair; every request is kept in .requests.
    """

    def __init__(self):
        self.requests: list[httpx.Request] = []
        tmdb = urlsplit(metadata.TMDB_BASE_URL).hostname
        base = urlsplit(metadata.TMDB_BASE_URL).path.rstrip("/")
        self.routes = {
            (tmdb, "GET", f"{base}/movie/603"): {"id": 603, "title": "The Matrix", "release_date": "1999-03-31"},
            (tmdb, "GET", f"{base}/tv/1399"): {
                "id": 1399,
                "name": "Dragons",
                "first_air_date": "2011-04-17",
                "external_ids": {"tvdb_id": 121361},
            },
            (tmdb, "GET", f"{base}/tv/5"): {"id": 5, "name": "No TVDB", "external_ids": {}},
            (tmdb, "GET", f"{base}/search/multi"): {
                "results": [
                    {"id": 603, "media_type": "movie", "title": "The Matrix", "release_date": "1999-03-31"},
                    {"id": 1, "media_type": "person", "name": "Someone"},
                ]
            },
            ("radarr.test", "GET", "/api/v3/movie/lookup/tmdb"): {"title": "The Matrix", "tmdbId": 603},
            ("radarr.test", "GET", "/api/v3/rootfolder"): [{"path": "/movies"}, {"path": "/kids-movies"}],
            ("radarr.test", "GET", "/api/v3/qualityprofile"): [{"id": 1, "name": "Any"}, {"id": 4, "name": "HD-1080p"}],
            ("radarr.test", "POST", "/api/v3/movie"): (201, {"id": 10}),
            ("sonarr.test", "GET", "/api/v3/series/lookup"): [{"title": "Dragons", "tvdbId": 121361}],
            ("sonarr.test", "GET", "/api/v3/rootfolder"): [{"path": "/tv"}],
            ("sonarr.test", "GET", "/api/v3/qualityprofile"): [{"id": 7, "name": "HD"}],
            ("sonarr.test", "POST", "/api/v3/series"): (201, {"id": 20}),
        }

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        answer = self.routes.get((request.url.host, request.method, request.url.path))
        if answer is None:
            return httpx.Response(404, json={"message": "not found"})
        status, body = answer if isinstance(answer, tuple) else (200, answer)
        return httpx.Response(status, text=body) if isinstance(body, str) else httpx.Response(status, json=body)

    def sent(self, host: str, method: str = "POST") -> list[httpx.Request]:
        return [r for r in self.requests if r.url.host == host and r.method == method]


@pytest.fixture
def servers(monkeypatch):
    fake = FakeServers()
    real_client = httpx.Client

    def client_with_fake(*args, **kwargs):
        return real_client(*args, transport=httpx.MockTransport(fake), **kwargs)

    monkeypatch.setattr(media_requests.httpx, "Client", client_with_fake)
    monkeypatch.setattr(metadata, "TMDB_API_KEY", "test-key")
    for downloader, url, key in [
        (media_requests.radarr, RADARR, "radarr-key"),
        (media_requests.sonarr, SONARR, "sonarr-key"),
    ]:
        monkeypatch.setattr(downloader, "url", url)
        monkeypatch.setattr(downloader, "key", key)
        monkeypatch.setattr(downloader, "root_folder", "")
        monkeypatch.setattr(downloader, "quality_profile", "")
    return fake


def _request(client, tmdb_id: int, media_type: str):
    return client.post("/api/requests", json={"tmdb_id": tmdb_id, "media_type": media_type}, headers=HEADERS)


# ---------------------------------------------------------------------------
# Search
# ---------------------------------------------------------------------------


def test_search_treats_percent_and_underscore_as_plain_text(admin):
    add_video("100% Wolf")
    add_video("Under_score")
    add_video("Plain title")
    add_video("Back\\slash")

    def titles(q):
        return sorted(r["title"] for r in admin.get("/api/search", params={"q": q}).json()["library"])

    assert titles("0%") == ["100% Wolf"]
    assert titles("r_s") == ["Under_score"]
    assert titles("%%") == []
    assert titles("__") == []
    assert titles("k\\s") == ["Back\\slash"]
    assert titles("TITLE") == ["Plain title"]  # case doesn't matter


def test_search_hides_missing_and_hidden_titles(admin):
    from datetime import UTC, datetime

    add_video("Gone film", missing_since=datetime.now(UTC))
    hidden = add_video("Hidden film")
    add_video("Shown film")
    admin.put(f"/api/media/{hidden}/hidden", json={"hidden": True}, headers=HEADERS)
    found = [r["title"] for r in admin.get("/api/search", params={"q": "film"}).json()["library"]]
    assert found == ["Shown film"]


def test_search_lists_tmdb_titles_with_their_library_status(admin, servers):
    add_video("The Matrix", tmdb_id=603, tmdb_type="movie")
    answer = admin.get("/api/search", params={"q": "matrix"}).json()
    assert answer["online_error"] is None
    assert [(r["tmdb_id"], r["in_library"]) for r in answer["online"]] == [(603, True)]  # people left out
    assert answer["radarr"] is True and answer["sonarr"] is True


# ---------------------------------------------------------------------------
# Radarr and Sonarr
# ---------------------------------------------------------------------------


def test_movie_request_is_sent_to_radarr_with_search_on(admin, servers):
    answer = _request(admin, 603, "movie")
    assert answer.status_code == 200, answer.text
    assert answer.json()["status"] == "sent"
    assert answer.json()["title"] == "The Matrix"
    assert answer.json()["year"] == 1999

    lookup = next(r for r in servers.requests if r.url.path == "/api/v3/movie/lookup/tmdb")
    assert lookup.url.params["tmdbId"] == "603"
    (posted,) = servers.sent("radarr.test")
    assert posted.headers["X-Api-Key"] == "radarr-key"
    body = json.loads(posted.content)
    assert body["tmdbId"] == 603
    assert body["rootFolderPath"] == "/movies"  # the first one, when none is named
    assert body["qualityProfileId"] == 1
    assert body["monitored"] is True
    assert body["addOptions"] == {"searchForMovie": True}
    assert servers.sent("sonarr.test") == []


def test_named_root_folder_and_quality_profile_are_used(admin, servers, monkeypatch):
    monkeypatch.setattr(media_requests.radarr, "root_folder", "/kids-movies")
    monkeypatch.setattr(media_requests.radarr, "quality_profile", "HD-1080p")
    _request(admin, 603, "movie")
    body = json.loads(servers.sent("radarr.test")[0].content)
    assert body["rootFolderPath"] == "/kids-movies"
    assert body["qualityProfileId"] == 4


def test_show_request_is_sent_to_sonarr_by_tvdb_id(admin, servers):
    answer = _request(admin, 1399, "tv")
    assert answer.json()["status"] == "sent"
    lookup = next(r for r in servers.requests if r.url.path == "/api/v3/series/lookup")
    assert lookup.url.params["term"] == "tvdb:121361"
    (posted,) = servers.sent("sonarr.test")
    assert posted.headers["X-Api-Key"] == "sonarr-key"
    body = json.loads(posted.content)
    assert body["rootFolderPath"] == "/tv"
    assert body["qualityProfileId"] == 7
    assert body["seasonFolder"] is True
    assert body["addOptions"] == {"monitor": "all", "searchForMissingEpisodes": True}


def test_already_added_counts_as_sent(admin, servers):
    servers.routes[("radarr.test", "POST", "/api/v3/movie")] = (
        400,
        '[{"errorMessage": "This movie has already been added"}]',
    )
    answer = _request(admin, 603, "movie").json()
    assert answer["status"] == "sent"
    assert "already has it" in answer["detail"]


def test_a_refused_request_is_saved_as_failed_and_can_be_retried(admin, servers):
    servers.routes[("radarr.test", "POST", "/api/v3/movie")] = (500, {"message": "boom"})
    assert _request(admin, 603, "movie").json()["status"] == "failed"
    servers.routes[("radarr.test", "POST", "/api/v3/movie")] = (201, {"id": 10})
    assert _request(admin, 603, "movie").json()["status"] == "sent"
    assert len(admin.get("/api/requests").json()["requests"]) == 1  # the same request, retried


def test_a_wrong_api_key_is_explained(admin, servers):
    servers.routes[("radarr.test", "GET", "/api/v3/movie/lookup/tmdb")] = (401, {"message": "Unauthorized"})
    answer = _request(admin, 603, "movie").json()
    assert answer["status"] == "failed"
    assert "API key" in answer["detail"]
    assert "radarr-key" not in answer["detail"]


def test_a_sent_request_isnt_sent_twice(admin, servers):
    _request(admin, 603, "movie")
    _request(admin, 603, "movie")
    assert len(servers.sent("radarr.test")) == 1


def test_show_without_tvdb_id_fails_without_calling_sonarr(admin, servers):
    answer = _request(admin, 5, "tv").json()
    assert answer["status"] == "failed"
    assert servers.sent("sonarr.test", "GET") == []


def test_without_radarr_the_request_is_kept_as_pending(admin, servers, monkeypatch):
    monkeypatch.setattr(media_requests.radarr, "url", "")
    answer = _request(admin, 603, "movie").json()
    assert answer["status"] == "pending"
    assert servers.sent("radarr.test", "GET") == []


def test_a_title_already_in_the_library_isnt_requested(admin, servers):
    add_video("The Matrix", tmdb_id=603, tmdb_type="movie")
    assert _request(admin, 603, "movie").status_code == 409
    assert servers.sent("radarr.test") == []


def test_kids_cant_request_or_search_online(admin, servers):
    admin.post(
        "/api/users",
        json={"username": "kid", "password": "kid password 1", "is_kid": True, "max_rating_level": 4},
        headers=HEADERS,
    )
    admin.post("/api/auth/logout", headers=HEADERS)
    admin.post("/api/auth/login", json={"username": "kid", "password": "kid password 1"}, headers=HEADERS)
    assert _request(admin, 603, "movie").status_code == 403
    assert admin.get("/api/requests").status_code == 403
    answer = admin.get("/api/search", params={"q": "matrix"}).json()
    assert answer["online"] == []
    assert answer["can_request"] is False
    assert servers.requests == []  # TMDB wasn't even asked


def test_arrived_titles_are_marked_available(admin, servers):
    _request(admin, 603, "movie")
    add_video("The Matrix", tmdb_id=603, tmdb_type="movie")
    media_requests.mark_available()
    (row,) = admin.get("/api/requests").json()["requests"]
    assert row["status"] == "available"
