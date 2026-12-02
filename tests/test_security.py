import base64
import sqlite3

from homemedia import backup
from homemedia.security import LoginGuard

from .conftest import PASSWORD, USER, api


def test_guard_blocks_after_repeated_failures():
    g = LoginGuard(max_failures=3, window_seconds=60, block_seconds=60)
    for _ in range(2):
        g.failure("1.2.3.4")
    assert g.blocked_for("1.2.3.4") == 0
    g.failure("1.2.3.4")
    assert g.blocked_for("1.2.3.4") > 0
    assert g.blocked_for("5.6.7.8") == 0  # other devices unaffected
    g2 = LoginGuard(max_failures=3)
    g2.failure("x"); g2.failure("x"); g2.success("x"); g2.failure("x"); g2.failure("x")
    assert g2.blocked_for("x") == 0  # a correct login resets the count


def _shrink_guard(client):
    g = client.app.state.login_guard
    g.max_failures = 3
    return g


def test_music_api_blocks_password_guessing(client):
    _shrink_guard(client)
    for _ in range(3):
        r = client.get("/rest/ping", params={"u": USER, "p": "wrong", "f": "json"}).json()
        assert r["subsonic-response"]["error"]["code"] == 40
    # Even the right password is refused while blocked.
    r = client.get("/rest/ping", params={"u": USER, "p": PASSWORD, "f": "json"}).json()
    assert "Too many wrong passwords" in r["subsonic-response"]["error"]["message"]


def test_status_page_and_webdav_share_the_limit(client):
    _shrink_guard(client)
    assert client.get("/status").status_code == 401           # no credentials: not counted
    assert client.request("PROPFIND", "/dav/").status_code == 401  # challenge: not counted
    for _ in range(2):
        assert client.get("/status", auth=(USER, "nope")).status_code == 401
    assert client.request("PROPFIND", "/dav/", auth=(USER, "nope")).status_code == 401
    assert client.get("/status", auth=(USER, PASSWORD)).status_code == 429
    assert client.request("PROPFIND", "/dav/", auth=(USER, PASSWORD)).status_code == 429


def test_security_headers(client):
    r = client.get("/status", auth=(USER, PASSWORD))
    assert r.headers["x-frame-options"] == "DENY"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_backup_keeps_newest(client, tmp_path):
    api(client, "createPlaylist", name="Keep me")
    conf = tmp_path / "config.toml"
    conf.write_text("username = 'x'\n")
    paths = [backup.run(client.cfg, str(conf), keep=2) for _ in range(3)]
    files = sorted((client.cfg.data_dir / "backups").glob("homemedia-*.db"))
    assert len(files) <= 2 and paths[-1] in files
    name = sqlite3.connect(paths[-1]).execute("SELECT name FROM playlists").fetchone()[0]
    assert name == "Keep me"
    assert oct(paths[-1].stat().st_mode & 0o777) == "0o600"


def test_split_host():
    from homemedia.main import split_host
    assert split_host("homemedia.local:4533") == ("homemedia.local", "4533")
    assert split_host("homemedia.tail1234.ts.net") == ("homemedia.tail1234.ts.net", "")
    assert split_host("[fe80::1]:4533") == ("[fe80::1]", "4533")
    assert split_host("192.168.1.42:4533") == ("192.168.1.42", "4533")


def test_status_page_connection_details(client):
    page = client.get("/status", auth=(USER, PASSWORD), headers={"host": "homemedia.local:4533"}).text
    assert "http://homemedia.local:4533" in page and "<code>off</code>" in page
    page = client.get("/status", auth=(USER, PASSWORD), headers={"host": "homemedia.tail1234.ts.net"}).text
    assert "https://homemedia.tail1234.ts.net<" in page and "<code>443</code>" in page and "<code>on</code>" in page
