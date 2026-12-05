"""Adding a Live TV playlist on the page (link or uploaded file), against a real database.

Skipped when no test database answers (see conftest). The "web" playlists
are served by a tiny server on this computer, which the page may only use
when its host is listed in LIVE_TV_TRUSTED_HOSTS: that's the point of the
private-address check.
"""

import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app import livetv
from tests.conftest import FRONTEND_ORIGIN

pytestmark = pytest.mark.usefixtures("empty_db")

ORIGIN = {"Origin": FRONTEND_ORIGIN}

PLAYLIST = b"""#EXTM3U
#EXTINF:-1 tvg-id="news.one" tvg-logo="https://logos.example/news.png" group-title="News",News One
https://provider.example/live/user/secret/news.ts
#EXTINF:-1 group-title="Kids, Family",Cartoons
http://127.0.0.1:9/live/cartoons.ts
"""


def upload(client, data: bytes, name: str = "my channels.m3u"):
    return client.put(
        "/api/livetv/playlist/file",
        params={"name": name},
        content=data,
        headers={**ORIGIN, "Content-Type": "audio/x-mpegurl"},
    )


@pytest.fixture
def playlist_server() -> Iterator[str]:
    """A local web server answering /good.m3u with PLAYLIST (and 404 otherwise)."""

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith("/good.m3u"):
                self.send_response(200)
                self.send_header("Content-Type", "audio/x-mpegurl")
                self.send_header("Content-Length", str(len(PLAYLIST)))
                self.end_headers()
                self.wfile.write(PLAYLIST)
            else:
                self.send_response(404)
                self.end_headers()

        def log_message(self, *args):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_uploaded_playlist_lists_its_channels(admin):
    assert admin.get("/api/livetv/playlist").json()["origin"] == "none"
    assert admin.get("/api/livetv/channels").json()["m3u_configured"] is False

    answer = upload(admin, PLAYLIST)
    assert answer.status_code == 200, answer.text
    assert answer.json()["channels_count"] == 2

    listed = admin.get("/api/livetv/channels").json()
    assert listed["m3u_configured"] is True
    by_name = {c["name"]: c for c in listed["channels"]}
    assert by_name["News One"]["logo_url"] == "https://logos.example/news.png"
    assert by_name["News One"]["group_title"] == "News"
    assert by_name["Cartoons"]["group_title"] == "Kids, Family"

    info = admin.get("/api/livetv/playlist").json()
    assert info["origin"] == "file"
    assert info["file_name"] == "my channels.m3u"
    assert info["address"] is None

    # The automatic refresh reads the stored file again (same channels, same ids).
    ids = {c["id"] for c in listed["channels"]}
    refreshed = admin.post("/api/livetv/refresh", headers=ORIGIN).json()
    assert refreshed["status"] == "ok", refreshed
    assert {c["id"] for c in admin.get("/api/livetv/channels").json()["channels"]} == ids


def test_a_file_without_channels_changes_nothing(admin):
    assert upload(admin, PLAYLIST).status_code == 200
    answer = upload(admin, b"<html>not a playlist</html>", name="oops.html")
    assert answer.status_code == 400
    assert "No channels" in answer.json()["detail"]
    assert admin.get("/api/livetv/playlist").json()["file_name"] == "my channels.m3u"
    assert len(admin.get("/api/livetv/channels").json()["channels"]) == 2


def test_only_administrators_change_the_playlist(admin):
    answer = admin.post("/api/users", json={"username": "guest", "password": "guest password 1"}, headers=ORIGIN)
    assert answer.status_code == 201, answer.text
    admin.post("/api/auth/logout", headers=ORIGIN)
    assert (
        admin.post(
            "/api/auth/login", json={"username": "guest", "password": "guest password 1"}, headers=ORIGIN
        ).status_code
        == 200
    )

    assert upload(admin, PLAYLIST).status_code == 403
    assert (
        admin.put("/api/livetv/playlist/url", json={"url": "https://x.example/a.m3u"}, headers=ORIGIN).status_code
        == 403
    )
    assert admin.delete("/api/livetv/playlist", headers=ORIGIN).status_code == 403
    assert admin.get("/api/livetv/playlist").status_code == 403


def test_another_website_cant_upload_a_playlist(admin):
    answer = admin.put("/api/livetv/playlist/file", content=PLAYLIST, headers={"Origin": "https://evil.example"})
    assert answer.status_code == 403
    assert admin.get("/api/livetv/playlist").json()["origin"] == "none"


def test_a_link_to_a_private_address_is_refused(admin, playlist_server):
    answer = admin.put("/api/livetv/playlist/url", json={"url": f"{playlist_server}/good.m3u"}, headers=ORIGIN)
    assert answer.status_code == 400
    assert "private network" in answer.json()["detail"]
    assert admin.get("/api/livetv/playlist").json()["origin"] == "none"


def test_a_link_must_be_http(admin):
    answer = admin.put("/api/livetv/playlist/url", json={"url": "file:///etc/passwd"}, headers=ORIGIN)
    assert answer.status_code == 400
    assert admin.get("/api/livetv/playlist").json()["origin"] == "none"


def test_a_link_is_used_and_its_login_never_shown(admin, playlist_server, monkeypatch):
    monkeypatch.setattr(livetv, "LIVE_TV_TRUSTED_HOSTS", {"127.0.0.1"})
    url = f"{playlist_server}/good.m3u?username=me&password=s3cret"
    answer = admin.put("/api/livetv/playlist/url", json={"url": url}, headers=ORIGIN)
    assert answer.status_code == 200, answer.text
    assert answer.json()["channels_count"] == 2

    info = admin.get("/api/livetv/playlist").json()
    assert info["origin"] == "url"
    assert "s3cret" not in info["address"] and info["address"].endswith("/good.m3u?…")

    # A link that answers 404 is refused and the working one is kept.
    answer = admin.put("/api/livetv/playlist/url", json={"url": f"{playlist_server}/missing.m3u"}, headers=ORIGIN)
    assert answer.status_code == 400
    assert "HTTP 404" in answer.json()["detail"]
    assert admin.get("/api/livetv/playlist").json()["origin"] == "url"
    assert admin.post("/api/livetv/refresh", headers=ORIGIN).json()["status"] == "ok"


def test_page_playlist_channels_keep_the_private_address_block(admin):
    assert upload(admin, PLAYLIST).status_code == 200
    channels = admin.get("/api/livetv/channels").json()["channels"]
    cartoons = next(c for c in channels if c["name"] == "Cartoons")  # points at 127.0.0.1
    answer = admin.get(f"/api/livetv/stream/{cartoons['id']}")
    assert answer.status_code == 403
    assert "private network" in answer.json()["detail"]


def test_removing_the_playlist_turns_live_tv_off(admin):
    assert upload(admin, PLAYLIST).status_code == 200
    answer = admin.delete("/api/livetv/playlist", headers=ORIGIN)
    assert answer.status_code == 200
    assert answer.json()["m3u_configured"] is False
    listed = admin.get("/api/livetv/channels").json()
    assert listed == {"m3u_configured": False, "xmltv_configured": False, "channels": []}
    assert admin.get("/api/livetv/playlist").json()["origin"] == "none"


def test_a_removed_page_playlist_never_gets_the_local_file_exemption(admin, monkeypatch, tmp_path):
    # .env names a local file that can't be read, so removing the page
    # playlist leaves its channels in place (found by a CodeRabbit review).
    monkeypatch.setattr(livetv, "ALLOWED_LOCAL_DIRS", [tmp_path])
    monkeypatch.setattr(livetv, "LIVE_TV_M3U_URL", str(tmp_path / "missing.m3u"))
    assert upload(admin, PLAYLIST).status_code == 200
    summary = admin.delete("/api/livetv/playlist", headers=ORIGIN).json()
    assert summary["status"] == "partial", summary
    channels = admin.get("/api/livetv/channels").json()["channels"]
    cartoons = next(c for c in channels if c["name"] == "Cartoons")
    answer = admin.get(f"/api/livetv/stream/{cartoons['id']}")
    assert answer.status_code == 403
    assert "private network" in answer.json()["detail"]


def test_only_channels_from_your_own_file_are_marked_local(admin, monkeypatch, tmp_path):
    from sqlalchemy import select

    from app.db import SessionLocal
    from app.models import LiveChannel

    (tmp_path / "mine.m3u").write_bytes(PLAYLIST)
    monkeypatch.setattr(livetv, "ALLOWED_LOCAL_DIRS", [tmp_path])
    monkeypatch.setattr(livetv, "LIVE_TV_M3U_URL", str(tmp_path / "mine.m3u"))
    assert admin.post("/api/livetv/refresh", headers=ORIGIN).json()["status"] == "ok"
    with SessionLocal() as db:
        assert all(db.scalars(select(LiveChannel.from_local_file)))
    assert upload(admin, PLAYLIST).status_code == 200  # same channels, now from the page
    with SessionLocal() as db:
        assert not any(db.scalars(select(LiveChannel.from_local_file)))


def test_a_link_with_a_bad_port_is_a_clear_400(admin):
    answer = admin.put("/api/livetv/playlist/url", json={"url": "http://example.com:99999/a.m3u"}, headers=ORIGIN)
    assert answer.status_code == 400


def test_switching_env_from_your_file_to_a_web_link_withdraws_the_exemption(admin, monkeypatch, tmp_path):
    from app.db import SessionLocal
    from app.models import LiveChannel

    (tmp_path / "mine.m3u").write_bytes(PLAYLIST)
    monkeypatch.setattr(livetv, "ALLOWED_LOCAL_DIRS", [tmp_path])
    monkeypatch.setattr(livetv, "LIVE_TV_M3U_URL", str(tmp_path / "mine.m3u"))
    assert admin.post("/api/livetv/refresh", headers=ORIGIN).json()["status"] == "ok"
    with SessionLocal() as db:
        channel = db.query(LiveChannel).filter_by(name="Cartoons").one()
        assert livetv.trusted_channel_host(channel, livetv.playlist_source(db)) == "127.0.0.1"
        monkeypatch.setattr(livetv, "LIVE_TV_M3U_URL", "https://provider.example/list.m3u")
        assert livetv.trusted_channel_host(channel, livetv.playlist_source(db)) is None


def test_a_relay_token_loses_the_exemption_when_the_playlist_changes(admin, monkeypatch, tmp_path):
    from app.db import SessionLocal
    from app.models import LiveChannel

    (tmp_path / "mine.m3u").write_bytes(PLAYLIST)
    monkeypatch.setattr(livetv, "ALLOWED_LOCAL_DIRS", [tmp_path])
    monkeypatch.setattr(livetv, "LIVE_TV_M3U_URL", str(tmp_path / "mine.m3u"))
    assert admin.post("/api/livetv/refresh", headers=ORIGIN).json()["status"] == "ok"
    with SessionLocal() as db:
        channel_id = db.query(LiveChannel).filter_by(name="Cartoons").one().id
    token = livetv._relay_address(channel_id, "http://127.0.0.1:9/seg.ts", "127.0.0.1").rsplit("/", 1)[-1]
    monkeypatch.setattr(livetv, "LIVE_TV_M3U_URL", "https://provider.example/list.m3u")
    answer = admin.get(f"/api/livetv/stream/{channel_id}/relay/{token}")
    assert answer.status_code == 403
    assert "private network" in answer.json()["detail"]


def test_a_channel_without_a_name_never_shows_its_full_address():
    channels, _ = livetv.parse_m3u("#EXTM3U\n#EXTINF:-1,\nhttp://host/live/alice/s3cret/1.ts\n")
    assert channels[0].name == "http://host/…/1.ts"
