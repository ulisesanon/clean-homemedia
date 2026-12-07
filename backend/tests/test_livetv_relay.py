"""Live TV relay safety (livetv.py): tokens instead of provider addresses, and no private networks.

No real network is used: name lookups (anyio.getaddrinfo) and the provider's
server (an httpx MockTransport) are faked.
"""

import ipaddress
import socket

import anyio
import httpx
import pytest

from app import livetv
from tests.conftest import FRONTEND_ORIGIN

PROVIDER = "http://iptv.example.com:8080/live/user123/pass456/"


@pytest.fixture(autouse=True)
def fresh_tokens():
    livetv._relay_tokens.clear()
    yield
    livetv._relay_tokens.clear()


@pytest.fixture
def dns(monkeypatch):
    """Fake name lookups: set answers[host] = ["93.184.216.34", ...]."""
    answers: dict[str, list[str]] = {}

    async def fake_getaddrinfo(host, port, *, type=0, **_kwargs):
        try:
            ipaddress.ip_address(host)  # an address, not a name: it's its own answer
            answers.setdefault(host, [host])
        except ValueError:
            pass
        if host not in answers:
            raise socket.gaierror("unknown host")
        return [
            (socket.AF_INET6 if ":" in ip else socket.AF_INET, socket.SOCK_STREAM, 6, "", (ip, port))
            for ip in answers[host]
        ]

    monkeypatch.setattr(anyio, "getaddrinfo", fake_getaddrinfo)
    return answers


def _streamed(data: bytes):
    """A response body that arrives piece by piece, as from a real server (relayed with aiter_raw)."""

    async def pieces():
        yield data

    return pieces()


def _token_of(relay_path: str) -> str:
    return relay_path.rsplit("/", 1)[1]


# ---------------------------------------------------------------------------
# Playlist rewriting and tokens
# ---------------------------------------------------------------------------

PLAYLIST = """#EXTM3U
#EXT-X-VERSION:7
#EXT-X-TARGETDURATION:6
#EXT-X-KEY:METHOD=AES-128,URI="key.bin?token=abc"
#EXT-X-MAP:URI="init.mp4"
#EXT-X-SESSION-DATA:DATA-ID="x",URI="data:application/json,{}"
#EXTINF:6.0,
seg1.ts
#EXTINF:6.0,
http://cdn.example.net/user123/pass456/seg2.ts
"""


def test_every_playlist_address_becomes_a_relay_token():
    text = livetv._rewrite_hls_playlist(PLAYLIST, PROVIDER + "index.m3u8", 7, None)
    # Nothing of the provider's addresses (or the login inside them) reaches the browser.
    for secret in ("iptv.example.com", "cdn.example.net", "user123", "pass456", "token=abc"):
        assert secret not in text
    lines = text.splitlines()
    uris = [line for line in lines if line and not line.startswith("#")]
    assert len(uris) == 2
    assert all(line.startswith("/api/livetv/stream/7/relay/") for line in uris)
    assert 'URI="/api/livetv/stream/7/relay/' in next(line for line in lines if line.startswith("#EXT-X-KEY"))
    assert 'URI="/api/livetv/stream/7/relay/' in next(line for line in lines if line.startswith("#EXT-X-MAP"))
    assert 'URI="data:application/json,{}"' in text  # data: addresses carry nothing to hide

    # Each token stands for the full (absolute) provider address.
    assert livetv.relay_target(7, _token_of(uris[0])) == (PROVIDER + "seg1.ts", None)
    assert livetv.relay_target(7, _token_of(uris[1])) == ("http://cdn.example.net/user123/pass456/seg2.ts", None)


def test_a_token_only_works_for_its_own_channel():
    path = livetv._relay_address(7, PROVIDER + "seg1.ts", None)
    assert livetv.relay_target(8, _token_of(path)) is None
    assert livetv.relay_target(7, "made-up-token") is None
    assert livetv.relay_target(7, _token_of(path)) is not None


def test_tokens_expire_and_renew_on_use(monkeypatch):
    now = [1000.0]
    monkeypatch.setattr(livetv.time, "monotonic", lambda: now[0])
    token = _token_of(livetv._relay_address(7, PROVIDER + "live.m3u8", None))
    now[0] += livetv.RELAY_TOKEN_SECONDS - 1
    assert livetv.relay_target(7, token) is not None  # used: good for another 10 minutes
    now[0] += livetv.RELAY_TOKEN_SECONDS - 1
    assert livetv.relay_target(7, token) is not None
    now[0] += livetv.RELAY_TOKEN_SECONDS + 1
    assert livetv.relay_target(7, token) is None


def test_the_token_list_cant_grow_without_limit(monkeypatch):
    monkeypatch.setattr(livetv, "RELAY_MAX_TOKENS", 5)
    for n in range(20):
        livetv._relay_address(1, f"{PROVIDER}seg{n}.ts", None)
    assert len(livetv._relay_tokens) <= 5


# ---------------------------------------------------------------------------
# Private addresses
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "ips",
    [
        ["10.0.0.1"],
        ["127.0.0.1"],
        ["192.168.1.20"],
        ["169.254.169.254"],  # cloud metadata service
        ["::1"],
        ["fd00::1"],
        ["93.184.216.34", "10.0.0.1"],  # one private answer is enough to refuse
        ["100.64.0.1"],  # carrier-grade NAT / Tailscale range
    ],
)
def test_private_network_addresses_are_refused(dns, ips):
    dns["stream.example.com"] = ips
    with pytest.raises(livetv.LiveTvError) as error:
        anyio.run(livetv._approved_addresses, "stream.example.com", 80)
    assert error.value.status_code == 403


def test_public_addresses_are_used_ipv4_first(dns):
    dns["stream.example.com"] = ["2606:2800:220:1::1", "93.184.216.34"]
    assert anyio.run(livetv._approved_addresses, "stream.example.com", 80) == ["93.184.216.34", "2606:2800:220:1::1"]


def test_unknown_host_is_a_502(dns):
    with pytest.raises(livetv.LiveTvError) as error:
        anyio.run(livetv._approved_addresses, "nowhere.invalid", 80)
    assert error.value.status_code == 502


class FakeProvider:
    """The provider's servers: routes maps a full URL (by name) to a response factory."""

    def __init__(self, ip_to_host: dict[str, str]):
        self.ip_to_host = ip_to_host
        self.routes: dict[str, callable] = {}
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        host = self.ip_to_host.get(request.url.host, request.url.host)
        by_name = str(request.url.copy_with(host=host))
        factory = self.routes.get(by_name)
        return factory(request) if factory else httpx.Response(404)


def _send(provider: FakeProvider, address: str, channel_host=None, **kwargs):
    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(provider)) as client:
            response, final = await livetv._send_relayed(client, address, {}, channel_host, **kwargs)
            await response.aread()
            await response.aclose()
            return response, final

    return anyio.run(go)


def test_relay_connects_to_the_checked_address_and_keeps_the_name(dns):
    dns["stream.example.com"] = ["93.184.216.34"]
    provider = FakeProvider({"93.184.216.34": "stream.example.com"})
    provider.routes["http://stream.example.com/live.ts"] = lambda r: httpx.Response(200, content=b"video")
    response, final = _send(provider, "http://stream.example.com/live.ts")
    assert response.status_code == 200
    assert final == "http://stream.example.com/live.ts"
    (request,) = provider.requests
    assert request.url.host == "93.184.216.34"  # connected to exactly the address that was checked
    assert request.headers["host"] == "stream.example.com"


def test_every_redirect_hop_is_checked(dns):
    dns["stream.example.com"] = ["93.184.216.34"]
    dns["router.local"] = ["192.168.1.1"]
    provider = FakeProvider({"93.184.216.34": "stream.example.com"})
    provider.routes["http://stream.example.com/live.ts"] = lambda r: httpx.Response(
        302, headers={"Location": "http://router.local/admin"}
    )
    with pytest.raises(livetv.LiveTvError) as error:
        _send(provider, "http://stream.example.com/live.ts")
    assert error.value.status_code == 403
    assert all(r.url.host != "192.168.1.1" for r in provider.requests)  # never contacted


def test_endless_redirects_stop(dns):
    dns["stream.example.com"] = ["93.184.216.34"]
    provider = FakeProvider({"93.184.216.34": "stream.example.com"})
    provider.routes["http://stream.example.com/a"] = lambda r: httpx.Response(302, headers={"Location": "/b"})
    provider.routes["http://stream.example.com/b"] = lambda r: httpx.Response(302, headers={"Location": "/a"})
    with pytest.raises(livetv.LiveTvError) as error:
        _send(provider, "http://stream.example.com/a")
    assert error.value.status_code == 502
    assert len(provider.requests) == livetv.MAX_RELAY_REDIRECTS + 1


def test_only_http_and_https_are_fetched(dns):
    provider = FakeProvider({})
    for address in ["file:///etc/passwd", "ftp://stream.example.com/x", "gopher://x/"]:
        with pytest.raises(livetv.LiveTvError) as error:
            _send(provider, address)
        assert error.value.status_code == 502
    assert provider.requests == []


def test_https_to_http_redirect_is_refused_for_page_links(dns):
    dns["lists.example.com"] = ["93.184.216.34"]
    provider = FakeProvider({"93.184.216.34": "lists.example.com"})
    provider.routes["https://lists.example.com/get.php?username=u&password=p"] = lambda r: httpx.Response(
        302, headers={"Location": "http://lists.example.com/plain.m3u"}
    )
    with pytest.raises(livetv.LiveTvError) as error:
        _send(provider, "https://lists.example.com/get.php?username=u&password=p", refuse_downgrade=True)
    assert "insecure" in error.value.message


def test_your_own_channel_host_skips_the_check(dns):
    # A channel from your own playlist file may point at your own network (e.g. an HDHomeRun).
    provider = FakeProvider({})
    provider.routes["http://192.168.1.50:5004/auto/v2"] = lambda r: httpx.Response(200, content=b"video")
    response, _ = _send(provider, "http://192.168.1.50:5004/auto/v2", channel_host="192.168.1.50")
    assert response.status_code == 200
    # ...but a redirect from it to another private host is still checked.
    provider.routes["http://192.168.1.50:5004/auto/v3"] = lambda r: httpx.Response(
        302, headers={"Location": "http://10.0.0.9/x"}
    )
    with pytest.raises(livetv.LiveTvError) as error:
        _send(provider, "http://192.168.1.50:5004/auto/v3", channel_host="192.168.1.50")
    assert error.value.status_code == 403


# ---------------------------------------------------------------------------
# open_stream: what reaches the browser
# ---------------------------------------------------------------------------


@pytest.fixture
def provider(dns, monkeypatch):
    dns["iptv.example.com"] = ["93.184.216.34"]
    fake = FakeProvider({"93.184.216.34": "iptv.example.com"})
    real_client = httpx.AsyncClient

    def client_with_fake(*args, **kwargs):
        return real_client(*args, transport=httpx.MockTransport(fake), **kwargs)

    monkeypatch.setattr(livetv.httpx, "AsyncClient", client_with_fake)
    return fake


def _open(url: str, channel_id: int = 3, range_header=None):
    async def go():
        opened = await livetv.open_stream(url, channel_id, None, range_header=range_header)
        body = opened.body
        if opened.chunks is not None:
            body = b"".join([chunk async for chunk in opened.chunks])
        return opened, body

    return anyio.run(go)


def test_hls_playlists_reach_the_browser_rewritten(provider):
    provider.routes[PROVIDER + "index.m3u8"] = lambda r: httpx.Response(
        200, text=PLAYLIST, headers={"Content-Type": "application/vnd.apple.mpegurl"}
    )
    opened, body = _open(PROVIDER + "index.m3u8")
    assert opened.media_type == "application/vnd.apple.mpegurl"
    assert b"pass456" not in body
    assert b"/api/livetv/stream/3/relay/" in body


def test_web_pages_from_the_provider_are_sent_as_plain_data(provider):
    provider.routes[PROVIDER + "1.ts"] = lambda r: httpx.Response(
        200, content=_streamed(b"<script>alert(1)</script>"), headers={"Content-Type": "text/html"}
    )
    opened, _ = _open(PROVIDER + "1.ts")
    assert opened.media_type == "application/octet-stream"


def test_provider_errors_become_502(provider):
    provider.routes[PROVIDER + "1.ts"] = lambda r: httpx.Response(403, text="banned")
    with pytest.raises(livetv.LiveTvError) as error:
        _open(PROVIDER + "1.ts")
    assert error.value.status_code == 502
    assert "banned" not in error.value.message


def test_only_simple_byte_ranges_are_passed_on(provider):
    def answer(request):
        if "range" in request.headers:
            return httpx.Response(
                206,
                content=_streamed(b"0123"),
                headers={"Content-Type": "video/mp2t", "Content-Range": "bytes 0-3/100"},
            )
        return httpx.Response(200, content=_streamed(b"whole"), headers={"Content-Type": "video/mp2t"})

    provider.routes[PROVIDER + "1.ts"] = answer
    opened, body = _open(PROVIDER + "1.ts", range_header="bytes=0-3")
    assert opened.status_code == 206
    assert opened.headers["content-range"] == "bytes 0-3/100"
    assert body == b"0123"
    opened, body = _open(PROVIDER + "1.ts", range_header="bytes=0-3\r\nX-Evil: 1")
    assert opened.status_code == 200
    assert "range" not in provider.requests[-1].headers


# ---------------------------------------------------------------------------
# The relay endpoint
# ---------------------------------------------------------------------------


@pytest.mark.usefixtures("empty_db")
def test_relay_endpoint_refuses_unknown_and_other_channels_tokens(admin):
    token = _token_of(livetv._relay_address(1, PROVIDER + "seg1.ts", None))
    assert admin.get("/api/livetv/stream/1/relay/made-up").status_code == 404
    assert admin.get(f"/api/livetv/stream/2/relay/{token}").status_code == 404
    admin.post("/api/auth/logout", headers={"Origin": FRONTEND_ORIGIN})
    assert admin.get(f"/api/livetv/stream/1/relay/{token}").status_code == 401


def test_a_silent_playlist_server_counts_against_the_playlist_deadline(provider, monkeypatch):
    """A server that connects but never sends headers: 504 within the
    playlist's limit, not after the stream's 60 s read limit (CodeRabbit)."""

    async def never_answers(*_args, **_kwargs):
        await anyio.sleep(30)

    monkeypatch.setattr(livetv, "PLAYLIST_DEADLINE_SECONDS", 0.2)
    monkeypatch.setattr(livetv, "_send_relayed", never_answers)
    with pytest.raises(livetv.LiveTvError) as error:
        _open(PROVIDER + "index.m3u8")
    assert error.value.status_code == 504
