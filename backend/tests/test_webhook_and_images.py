"""The Sonarr/Radarr library webhook (routes_library.py) and the poster proxy (images.py)."""

import base64
import shutil

import httpx
import pytest

from app import images, library, routes_library
from tests.conftest import FRONTEND_ORIGIN

# ---------------------------------------------------------------------------
# Library webhook
# ---------------------------------------------------------------------------


@pytest.fixture
def scans(monkeypatch) -> list[bool]:
    """Records scan requests instead of waking the (not running) library loop."""
    requested: list[bool] = []
    monkeypatch.setattr(library, "request_scan_from_thread", lambda: requested.append(True))
    return requested


def _basic(password: str, user: str = "sonarr") -> dict:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


def test_webhook_is_off_without_a_token(client, scans, monkeypatch):
    monkeypatch.setattr(routes_library, "WEBHOOK_TOKEN", "")
    answer = client.post("/api/hooks/library", headers={"X-Webhook-Token": ""})
    assert answer.status_code == 404
    assert scans == []


def test_webhook_refuses_a_wrong_or_missing_token(client, scans, monkeypatch):
    monkeypatch.setattr(routes_library, "WEBHOOK_TOKEN", "s3cret-token")
    for headers in [{}, {"X-Webhook-Token": "wrong"}, _basic("wrong"), {"Authorization": "Basic !!!not-base64"}]:
        answer = client.post("/api/hooks/library", headers=headers)
        assert answer.status_code == 401, headers
    # The token in the address doesn't count (addresses end up in logs).
    assert client.post("/api/hooks/library?token=s3cret-token").status_code == 401
    assert scans == []


def test_webhook_accepts_the_token_as_a_header_or_basic_auth_password(client, scans, monkeypatch):
    monkeypatch.setattr(routes_library, "WEBHOOK_TOKEN", "s3cret-token")
    answer = client.post(
        "/api/hooks/library", headers={"X-Webhook-Token": "s3cret-token"}, json={"eventType": "Download"}
    )
    assert answer.status_code == 202
    assert answer.json() == {"scan": "requested"}
    assert client.post("/api/hooks/library", headers=_basic("s3cret-token")).status_code == 202
    assert scans == [True, True]


def test_webhook_needs_no_sign_in_but_other_hooks_do(client, scans, monkeypatch):
    monkeypatch.setattr(routes_library, "WEBHOOK_TOKEN", "s3cret-token")
    assert client.post("/api/hooks/library", headers={"X-Webhook-Token": "s3cret-token"}).status_code == 202
    assert client.post("/api/hooks/other", headers={"Origin": FRONTEND_ORIGIN}).status_code in (401, 404)


# ---------------------------------------------------------------------------
# Poster proxy
# ---------------------------------------------------------------------------


class FakeTmdbImages:
    """A stand-in for TMDB's image server, plugged into httpx."""

    def __init__(self, body: bytes = b"\x89PNG fake picture", status: int = 200, chunks: int = 1):
        self.body, self.status, self.chunks = body, status, chunks
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.chunks > 1:
            return httpx.Response(self.status, content=iter([self.body] * self.chunks))
        return httpx.Response(self.status, content=self.body)


@pytest.fixture
def tmdb_images(monkeypatch):
    shutil.rmtree(images.cache_dir(), ignore_errors=True)
    fake = FakeTmdbImages()
    real_client = httpx.Client

    def client_with_fake(*args, **kwargs):
        return real_client(*args, transport=httpx.MockTransport(lambda request: fake(request)), **kwargs)

    monkeypatch.setattr(images.httpx, "Client", client_with_fake)
    yield fake
    shutil.rmtree(images.cache_dir(), ignore_errors=True)


def test_picture_is_downloaded_once_from_tmdb_and_then_served_from_the_cache(tmdb_images):
    path, media_type = images.image_file("w342", "abc123.png")
    assert media_type == "image/png"
    assert path.read_bytes() == tmdb_images.body
    assert len(tmdb_images.requests) == 1
    request = tmdb_images.requests[0]
    assert str(request.url) == f"{images.IMAGE_BASE_URL}/w342/abc123.png"

    images.image_file("w342", "abc123.png")
    assert len(tmdb_images.requests) == 1  # second time from the cache


@pytest.mark.parametrize(
    ("size", "name"),
    [
        ("w342", "../secret.jpg"),
        ("w342", "abc/def.jpg"),
        ("w342", "abc.svg"),
        ("w342", "abc.jpg?x=1"),
        ("w342", "abc.jpg\n"),
        ("w342", "évil.jpg"),
        ("w342", "a" * 101 + ".jpg"),
        ("original", "abc.jpg"),
        ("w342/..", "abc.jpg"),
    ],
)
def test_only_tmdb_shaped_names_and_sizes_are_fetched(tmdb_images, size, name):
    with pytest.raises(images.ImageError) as error:
        images.image_file(size, name)
    assert error.value.status_code == 404
    assert tmdb_images.requests == []


def test_too_large_picture_is_refused_and_nothing_is_kept(tmdb_images, monkeypatch):
    monkeypatch.setattr(images, "MAX_BYTES", 1000)
    tmdb_images.body = b"x" * 400
    tmdb_images.chunks = 3  # 1200 bytes in pieces
    with pytest.raises(images.ImageError) as error:
        images.image_file("w185", "big.jpg")
    assert error.value.status_code == 502
    folder = images.cache_dir() / "w185"
    assert list(folder.iterdir()) == []  # no half-written or temporary file left behind


@pytest.mark.parametrize(("status", "expected"), [(404, 404), (500, 502), (403, 502)])
def test_tmdb_errors_become_clear_answers(tmdb_images, status, expected):
    tmdb_images.status = status
    with pytest.raises(images.ImageError) as error:
        images.image_file("w780", "gone.jpg")
    assert error.value.status_code == expected
    assert not (images.cache_dir() / "w780" / "gone.jpg").exists()


def test_tmdb_unreachable_or_slow(monkeypatch):
    shutil.rmtree(images.cache_dir(), ignore_errors=True)
    real_client = httpx.Client
    for raised, expected in [(httpx.ConnectError("down"), 502), (httpx.ReadTimeout("slow"), 504)]:

        def failing(request, raised=raised):
            raise raised

        monkeypatch.setattr(
            images.httpx,
            "Client",
            lambda *a, failing=failing, **kw: real_client(*a, transport=httpx.MockTransport(failing), **kw),
        )
        with pytest.raises(images.ImageError) as error:
            images.image_file("w342", "poster.jpg")
        assert error.value.status_code == expected


def test_picture_endpoint_needs_sign_in_and_checks_names(admin, tmdb_images):
    assert admin.get("/api/images/w342/poster.jpg").status_code == 200
    assert admin.get("/api/images/w342/poster.jpg").headers["content-type"] == "image/jpeg"
    assert admin.get("/api/images/w342/poster.exe").status_code == 404
    assert admin.get("/api/images/huge/poster.jpg").status_code == 404
    admin.post("/api/auth/logout", headers={"Origin": FRONTEND_ORIGIN})
    assert admin.get("/api/images/w342/poster.jpg").status_code == 401
