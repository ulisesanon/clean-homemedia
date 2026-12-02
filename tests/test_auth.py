"""Profiles, logins, sessions and admin-only actions."""

import sqlite3

from homemedia import auth

from .conftest import ADMIN_PASSWORD, APP_HEADERS, PASSWORD, USER, login

H = APP_HEADERS


def test_passwords_are_hashed_and_salted():
    h1, h2 = auth.hash_secret("hunter22"), auth.hash_secret("hunter22")
    assert "hunter22" not in h1 and h1 != h2 and h1.startswith("scrypt$")
    assert auth.verify_secret("hunter22", h1) and auth.verify_secret("hunter22", h2)
    assert not auth.verify_secret("hunter23", h1)
    assert not auth.verify_secret("", h1) and not auth.verify_secret("x", None)
    assert not auth.verify_secret("x", "garbage")


def test_profiles_list_needs_no_login(vclient):
    vclient.cookies.clear()
    profiles = vclient.get("/api/profiles").json()["profiles"]
    assert [(p["name"], p["kind"], p["needs"]) for p in profiles] == [
        ("You", "admin", "password"), ("Sam", "member", "password"), ("Kids", "kids", "nothing")]
    assert all(k in p for p in profiles for k in ("id", "color"))
    assert "password_hash" not in str(profiles)


def test_login_me_and_settings(vclient):
    c = vclient
    c.cookies.clear()
    assert c.get("/api/me").status_code == 401
    assert c.get("/api/me").json()["error"]["code"] == "not_logged_in"
    r = c.post("/api/login", json={"profile": c.ids["member"], "password": "wrong one"}, headers=H)
    assert r.status_code == 401 and r.json()["error"]["code"] == "wrong_password"
    r = login(c, "member")
    cookie = r.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "secure" not in cookie
    me = c.get("/api/me").json()
    assert me["profile"] == {"id": c.ids["member"], "name": "Sam", "color": me["profile"]["color"], "kind": "member"}
    assert me["settings"]["autoplay"] is True and me["settings"]["cellular_quality"] == "auto"
    r = c.patch("/api/me/settings", json={"autoplay": False, "caption_style": "large"}, headers=H)
    assert r.status_code == 200 and r.json()["settings"]["autoplay"] is False
    assert c.get("/api/me").json()["settings"]["caption_style"] == "large"
    assert c.patch("/api/me/settings", json={"autoplay": "yes"}, headers=H).status_code == 400
    assert c.patch("/api/me/settings", json={"caption_style": "huge"}, headers=H).status_code == 400
    assert c.patch("/api/me/settings", json={"cellular_quality": "saver"}, headers=H).status_code == 200
    assert c.patch("/api/me/settings", json={"cellular_quality": "data_saver"}, headers=H).status_code == 400
    assert c.patch("/api/me/settings", json={"nope": True}, headers=H).status_code == 400


def test_changes_need_the_csrf_header(vclient):
    c = vclient
    r = c.post("/api/login", json={"profile": c.ids["kids"]})
    assert r.status_code == 403 and r.json()["error"]["code"] == "csrf"
    login(c, "member")
    assert c.patch("/api/me/settings", json={"autoplay": False}).status_code == 403
    assert c.get("/api/me").status_code == 200  # reading doesn't need it


def test_cookie_is_secure_over_https(vclient):
    c = vclient
    for headers in ({"x-forwarded-proto": "https"}, {"host": "homemedia.tail1234.ts.net"}):
        r = c.post("/api/login", json={"profile": c.ids["kids"]}, headers={**H, **headers})
        assert "secure" in r.headers["set-cookie"].lower()


def test_sessions_are_stored_hashed_and_end_on_logout(vclient):
    c = vclient
    login(c, "member")
    token = c.cookies.get(auth.SESSION_COOKIE)
    rows = sqlite3.connect(c.cfg.db_path).execute("SELECT token_hash FROM sessions").fetchall()
    assert rows and all(token not in r[0] for r in rows)
    assert c.post("/api/logout", headers=H).status_code == 204
    c.cookies.set(auth.SESSION_COOKIE, token)  # an old cookie no longer works
    assert c.get("/api/me").status_code == 401


def test_expired_session_is_refused(vclient):
    c = vclient
    login(c, "member")
    sqlite3.connect(c.cfg.db_path).execute("UPDATE sessions SET expires = 1").connection.commit()
    assert c.get("/api/me").status_code == 401


def test_wrong_passwords_are_limited(vclient):
    c = vclient
    c.app.state.login_guard.max_failures = 3
    for _ in range(3):
        c.post("/api/login", json={"profile": c.ids["admin"], "password": "nope nope"}, headers=H)
    r = c.post("/api/login", json={"profile": c.ids["admin"], "password": ADMIN_PASSWORD}, headers=H)
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0
    assert r.json()["error"]["code"] == "too_many_attempts"


def test_kids_profile_needs_household_pin_to_leave(vclient):
    c = vclient
    login(c, "kids")
    assert c.get("/api/me").json()["profile"]["kind"] == "kids"
    r = c.post("/api/switch-profile", json={"pin": "0000"}, headers=H)
    assert r.status_code == 403 and r.json()["error"]["code"] == "wrong_pin"
    assert c.post("/api/logout", headers=H).status_code == 403  # no way round it
    assert c.get("/api/me").status_code == 200
    assert c.post("/api/switch-profile", json={"pin": "1234"}, headers=H).status_code == 204
    assert c.get("/api/me").status_code == 401
    # Other profiles switch freely.
    login(c, "member")
    assert c.post("/api/switch-profile", json={}, headers=H).status_code == 204


def test_member_with_pin(vclient):
    c = vclient
    login(c, "admin")
    r = c.post("/api/admin/profiles", json={"name": "Alex", "kind": "member", "pin": "4321"}, headers=H)
    assert r.status_code == 201 and r.json()["needs"] == "pin"
    pid = r.json()["id"]
    c.cookies.clear()
    assert c.post("/api/login", json={"profile": pid, "pin": "1111"}, headers=H).status_code == 401
    assert c.post("/api/login", json={"profile": pid, "pin": "4321"}, headers=H).status_code == 200


def test_admin_only_actions(vclient):
    c = vclient
    login(c, "member")
    assert c.get("/api/admin/profiles").status_code == 403
    assert c.post("/api/admin/profiles", json={"name": "X", "kind": "admin", "password": "aaaaaaaa"},
                  headers=H).json()["error"]["code"] == "admin_only"
    assert c.post("/api/admin/scan", headers=H).status_code == 403
    login(c, "kids")
    assert c.get("/api/admin/profiles").status_code == 403

    login(c, "admin")
    listing = c.get("/api/admin/profiles").json()
    assert listing["household_pin_set"] is True and len(listing["profiles"]) == 3
    bad = [
        {"name": "A", "kind": "admin"},                              # admin needs a password
        {"name": "A", "kind": "member", "password": "short"},        # too short
        {"name": "A", "kind": "kids", "password": "long enough"},    # kids: no passwords
        {"name": "A", "kind": "kids", "pin": "12"},                  # PIN too short
        {"name": "", "kind": "kids"},
        {"name": "A", "kind": "boss", "password": "long enough"},
        {"name": "A", "kind": "kids", "color": "red"},
    ]
    for body in bad:
        assert c.post("/api/admin/profiles", json=body, headers=H).status_code == 400, body
    r = c.post("/api/admin/profiles", json={"name": "Little", "kind": "kids", "pin": "5555", "color": "#112233"},
               headers=H)
    assert r.status_code == 201 and r.json()["needs"] == "pin" and r.json()["color"] == "#112233"
    assert c.post("/api/admin/scan", headers=H).status_code == 202
    assert c.put("/api/admin/household-pin", json={"pin": "9999"}, headers=H).status_code == 204
    assert c.put("/api/admin/household-pin", json={"pin": "abc"}, headers=H).status_code == 400


def test_admin_safety_rails(vclient):
    c = vclient
    login(c, "admin")
    me = c.ids["admin"]
    assert c.delete(f"/api/admin/profiles/{me}", headers=H).json()["error"]["code"] == "cant_delete_self"
    r = c.patch(f"/api/admin/profiles/{me}", json={"kind": "member"}, headers=H)
    assert r.json()["error"]["code"] == "last_admin"
    assert c.patch(f"/api/admin/profiles/{me}", json={"is_admin": True}, headers=H).status_code == 400
    assert c.delete("/api/admin/profiles/pnope", headers=H).status_code == 404


def test_password_change_logs_profile_out(vclient):
    c = vclient
    login(c, "member")
    member_token = c.cookies.get(auth.SESSION_COOKIE)
    login(c, "admin")
    r = c.patch(f"/api/admin/profiles/{c.ids['member']}", json={"password": "a new password"}, headers=H)
    assert r.status_code == 200
    c.cookies.set(auth.SESSION_COOKIE, member_token)
    assert c.get("/api/me").status_code == 401
    login(c, "member", password="a new password")
    r = c.delete(f"/api/admin/profiles/{c.ids['kids']}", headers=H)
    assert r.status_code == 403  # a member can't delete profiles
    login(c, "admin")
    assert c.delete(f"/api/admin/profiles/{c.ids['kids']}", headers=H).status_code == 204
    assert len(c.get("/api/profiles").json()["profiles"]) == 2


def test_status_page_moved_and_accepts_admin_session(vclient):
    c = vclient
    c.cookies.clear()
    assert c.get("/status").status_code == 401
    assert c.get("/status", auth=(USER, PASSWORD)).status_code == 200  # music login still works
    login(c, "member")
    assert c.get("/status").status_code == 401   # members can't see it
    login(c, "admin")
    r = c.get("/status")
    assert r.status_code == 200 and "movies" in r.text and 'action="/status/scan"' in r.text
    r = c.post("/status/scan", follow_redirects=False)
    assert r.status_code == 303 and r.headers["location"] == "/status"
    # A form on another website can't press the button.
    assert c.post("/status/scan", headers={"origin": "https://evil.example"}).status_code == 403


def test_web_app_at_root(tmp_path, sample_mp4):
    from .conftest import _app_client
    gen = _app_client(tmp_path / "a", sample_mp4, None)
    (tmp_path / "a").mkdir()
    c = next(gen)
    r = c.get("/")
    assert r.status_code == 200 and "/status" in r.text  # placeholder until the app is installed
    gen.close()

    web = tmp_path / "web"
    web.mkdir()
    (web / "index.html").write_text("<!doctype html><title>app</title>")
    (web / "app.js").write_text("console.log('hi')")
    (tmp_path / "b").mkdir()
    gen = _app_client(tmp_path / "b", sample_mp4, None, web_dir=web)
    c = next(gen)
    assert c.get("/").text.startswith("<!doctype html><title>app")
    assert c.get("/app.js").text == "console.log('hi')"
    assert c.get("/api/profiles").status_code == 200   # the API still wins over app files
    assert c.get("/api/nope").status_code == 404
    gen.close()


def test_profiles_command_line(tmp_path, monkeypatch, capsys):
    import io

    from homemedia import profiles
    conf = tmp_path / "config.toml"
    conf.write_text(f'music_dir = "{tmp_path}/m"\ndata_dir = "{tmp_path}/d"\nusername = "u"\npassword = "p"\n')
    monkeypatch.setenv("HOMEMEDIA_CONFIG", str(conf))
    assert profiles.main(["has-admin"]) == 1
    monkeypatch.setattr("sys.stdin", io.StringIO("a good password\n"))
    assert profiles.main(["create-admin", "Owner"]) == 0
    assert profiles.main(["has-admin"]) == 0
    monkeypatch.setattr("sys.stdin", io.StringIO("another password\n"))
    assert profiles.main(["reset-password", "owner"]) == 0
    monkeypatch.setattr("sys.stdin", io.StringIO("2468\n"))
    assert profiles.main(["set-household-pin"]) == 0
    profiles.main(["list"])
    out = capsys.readouterr().out
    assert "Owner" in out and "admin" in out and "a good password" not in out
    from homemedia import db
    row = db.connect(tmp_path / "d" / "homemedia.db").execute("SELECT password_hash FROM profiles").fetchone()
    assert auth.verify_secret("another password", row[0])


def test_correct_login_does_not_reset_pin_guesses(vclient):
    """Someone with one valid PIN can't use it to reset the wrong-guess count."""
    c = vclient
    c.app.state.login_guard.max_failures = 10
    login(c, "admin")
    c.post("/api/admin/profiles", json={"name": "Alex", "kind": "member", "pin": "4321"}, headers=H)
    c.post("/api/admin/profiles", json={"name": "Little", "kind": "kids", "pin": "5555"}, headers=H)
    ids = {p["name"]: p["id"] for p in c.get("/api/profiles").json()["profiles"]}
    c.cookies.clear()
    for _ in range(9):                                         # 9 wrong guesses at Alex's PIN
        c.post("/api/login", json={"profile": ids["Alex"], "pin": "0000"}, headers=H)
    r = c.post("/api/login", json={"profile": ids["Little"], "pin": "5555"}, headers=H)
    assert r.status_code == 200                                # a correct login still works...
    c.post("/api/login", json={"profile": ids["Alex"], "pin": "0001"}, headers=H)
    r = c.post("/api/login", json={"profile": ids["Alex"], "pin": "4321"}, headers=H)
    assert r.status_code == 429                                # ...but the guesses still count
