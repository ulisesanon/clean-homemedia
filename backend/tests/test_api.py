"""The running backend against a real database: sign-in, access rules and
saving watch progress. Skipped when no test database answers (see conftest)."""

import shutil

import pytest

from app import auth
from tests.conftest import FRONTEND_ORIGIN, add_video

pytestmark = pytest.mark.usefixtures("empty_db")


def test_health_needs_no_sign_in(client):
    answer = client.get("/health")
    assert answer.status_code == 200
    assert answer.json()["status"] == "ok"


def test_everything_else_needs_sign_in(client):
    assert client.get("/api/media?version=2").status_code == 401
    assert client.get("/api/progress/1").status_code == 401
    assert client.get("/api/stream/1/direct").status_code == 401
    assert client.get("/api/auth/status").json() == {"user": None, "needs_setup": True}


def test_first_account_needs_the_setup_code(client):
    body = {"username": "ulises", "password": "correct horse battery", "setup_code": "WRONGCODE"}
    answer = client.post("/api/auth/setup", json=body, headers={"Origin": FRONTEND_ORIGIN})
    assert answer.status_code == 403
    assert client.get("/api/auth/status").json()["needs_setup"] is True


def test_first_account_signs_in_and_is_the_only_one(admin):
    status = admin.get("/api/auth/status").json()
    assert status["needs_setup"] is False
    assert status["user"]["username"] == "ulises"
    assert status["user"]["is_admin"] is True
    cookie = admin.cookies.get(auth.SESSION_COOKIE)
    assert cookie
    # The cookie must be out of reach of page scripts.
    answer = admin.post(
        "/api/auth/setup",
        json={"username": "other", "password": "correct horse battery", "setup_code": auth.SETUP_CODE},
        headers={"Origin": FRONTEND_ORIGIN},
    )
    assert answer.status_code == 409


def test_sign_in_cookie_is_http_only(client):
    answer = client.post(
        "/api/auth/setup",
        json={"username": "ulises", "password": "correct horse battery", "setup_code": auth.SETUP_CODE},
        headers={"Origin": FRONTEND_ORIGIN},
    )
    set_cookie = answer.headers["set-cookie"].lower()
    assert "httponly" in set_cookie
    assert "samesite=lax" in set_cookie


def test_changes_from_another_website_are_refused(admin):
    media_id = add_video()
    answer = admin.put(
        f"/api/progress/{media_id}", json={"position_seconds": 5}, headers={"Origin": "https://evil.example"}
    )
    assert answer.status_code == 403
    # A video request labelled cross-site by the browser is refused too, so
    # another website can't play your videos or list the library.
    answer = admin.get(f"/api/stream/{media_id}/direct", headers={"Sec-Fetch-Site": "cross-site"})
    assert answer.status_code == 403


@pytest.mark.parametrize("query", ["", "?include_hidden=true", "?version=1"])
def test_library_requires_current_catalog_version(admin, query):
    answer = admin.get(f"/api/media{query}")
    assert answer.status_code == 409
    assert answer.json() == {"detail": "The library API has changed. Reload this page to continue."}


def test_library_lists_videos_with_progress(admin):
    media_id = add_video("Film A")
    items = admin.get("/api/media?version=2").json()
    assert [item["title"] for item in items] == ["Film A"]
    assert items[0]["id"] == media_id
    assert items[0]["position_seconds"] == 0
    assert items[0]["completed"] is False
    # Only the extension, never the server-side path.
    assert items[0]["file_extension"] == "mp4"
    assert "file_path" not in items[0]


def _save(client, media_id, position, session=None, seq=None):
    body = {"position_seconds": position}
    if session is not None:
        body.update(session_number=session, save_seq=seq)
    answer = client.put(f"/api/progress/{media_id}", json=body, headers={"Origin": FRONTEND_ORIGIN})
    assert answer.status_code == 200, answer.text
    return answer.json()


def _new_session(client) -> int:
    answer = client.post("/api/progress/session", headers={"Origin": FRONTEND_ORIGIN})
    assert answer.status_code == 200
    return answer.json()["session_number"]


def test_progress_is_saved_and_completed_near_the_end(admin):
    media_id = add_video(duration_seconds=100.0)
    assert _save(admin, media_id, 40)["position_seconds"] == 40
    assert admin.get(f"/api/progress/{media_id}").json()["position_seconds"] == 40
    assert _save(admin, media_id, 96)["completed"] is True
    assert _save(admin, media_id, 500)["position_seconds"] == 100  # can't be past the end


def test_newer_page_wins_and_late_saves_are_ignored(admin):
    """The save-ordering rules from progress.save_progress."""
    media_id = add_video()
    old_page = _new_session(admin)
    new_page = _new_session(admin)
    assert new_page > old_page

    assert _save(admin, media_id, 10, old_page, 1)["position_seconds"] == 10
    assert _save(admin, media_id, 50, new_page, 1)["position_seconds"] == 50
    # The old page's late save arrives afterwards: ignored, the stored (newer) progress comes back.
    assert _save(admin, media_id, 20, old_page, 2)["position_seconds"] == 50
    # Within the new page, a higher save number wins even when it's earlier in the video (seeked back).
    assert _save(admin, media_id, 30, new_page, 2)["position_seconds"] == 30
    # ...and a lower save number from the same page is a late one: ignored.
    assert _save(admin, media_id, 45, new_page, 1)["position_seconds"] == 30
    # A save without numbers (made by hand, e.g. curl) always applies.
    assert _save(admin, media_id, 5)["position_seconds"] == 5


def test_bad_progress_values_are_refused(admin):
    media_id = add_video()
    for body in [{"position_seconds": -1}, {"position_seconds": "nan"}, {"position_seconds": 1, "duration_seconds": 0}]:
        answer = admin.put(f"/api/progress/{media_id}", json=body, headers={"Origin": FRONTEND_ORIGIN})
        assert answer.status_code == 422, body
    assert admin.get("/api/progress/999999").status_code == 404


def test_kids_only_see_titles_rated_for_them(admin):
    for_kids = add_video("Cartoon", certification="G")
    for_teens = add_video("Teen film", certification="PG-13")
    unrated = add_video("Unknown rating", certification=None)
    answer = admin.post(
        "/api/users",
        json={"username": "kid", "password": "kid password 1", "is_kid": True, "max_rating_level": 2},
        headers={"Origin": FRONTEND_ORIGIN},
    )
    assert answer.status_code == 201, answer.text
    admin.post("/api/auth/logout", headers={"Origin": FRONTEND_ORIGIN})
    answer = admin.post(
        "/api/auth/login", json={"username": "kid", "password": "kid password 1"}, headers={"Origin": FRONTEND_ORIGIN}
    )
    assert answer.status_code == 200, answer.text

    titles = {item["title"] for item in admin.get("/api/media?version=2").json()}
    assert titles == {"Cartoon"}
    assert admin.get(f"/api/progress/{for_kids}").status_code == 200
    assert admin.get(f"/api/progress/{for_teens}").status_code == 404
    assert admin.get(f"/api/progress/{unrated}").status_code == 404
    assert admin.get("/api/livetv/channels").status_code == 403  # kids get no Live TV


def test_watch_party_members_belong_to_the_person_who_made_them(admin):
    """Nobody can act in someone else's name in a party, or take over their place."""
    from app import watchparty
    from app.db import SessionLocal

    media_id = add_video()
    answer = admin.post("/api/watchparty/rooms", json={"media_id": media_id}, headers={"Origin": FRONTEND_ORIGIN})
    assert answer.status_code == 201, answer.text
    code = answer.json()["room"]["room_code"]
    host_member = answer.json()["member"]["id"]
    added = admin.post(
        "/api/users",
        json={"username": "guest", "password": "another good password"},
        headers={"Origin": FRONTEND_ORIGIN},
    )
    assert added.status_code == 201, added.text
    host_id = admin.get("/api/auth/status").json()["user"]["id"]
    guest_id = added.json()["id"]

    with SessionLocal() as db:
        assert watchparty.own_member(db, code, host_member, host_id) == host_member
        assert watchparty.own_member(db, code, host_member, guest_id) is None
        assert watchparty.own_member(db, "ZZZZZZ", host_member, host_id) is None
    with SessionLocal() as db:
        # The guest naming the host's member id gets a member of their own.
        guest = watchparty.join_room(db, code, "Guest", host_member, set(), guest_id)
        assert guest["id"] != host_member
    with SessionLocal() as db:
        # The host coming back keeps their member.
        assert watchparty.join_room(db, code, "Host", host_member, set(), host_id)["id"] == host_member

    # Deleting the guest's account keeps their member row (ownerless, so nobody
    # can reuse it): a still-open connection stays in the room's list until it
    # leaves, instead of acting there unlisted.
    assert admin.delete(f"/api/users/{guest_id}", headers={"Origin": FRONTEND_ORIGIN}).status_code == 200
    with SessionLocal() as db:
        from app.models import WatchPartyMember

        row = db.get(WatchPartyMember, guest["id"])
        assert row is not None and row.user_id is None
        assert watchparty.own_member(db, code, guest["id"], guest_id) is None

    # Over HTTP the change still works; a foreign member id is just ignored.
    answer = admin.post(
        f"/api/watchparty/rooms/{code}/state",
        json={"event_type": "seek", "position_seconds": 5, "member_id": guest["id"]},
        headers={"Origin": FRONTEND_ORIGIN},
    )
    assert answer.status_code == 200, answer.text
    assert answer.json()["changed"] is True


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="needs ffmpeg")
def test_subtitle_conversions_are_limited(admin, monkeypatch):
    """Past the limit a subtitle request is refused at once (503), not queued."""
    import os
    import threading
    from pathlib import Path

    from app import streamer

    media = Path(os.environ["MEDIA_DIR"])
    (media / "Subbed.mp4").write_bytes(b"not really a video")
    (media / "Subbed.srt").write_text("1\n00:00:01,000 --> 00:00:02,000\nHello\n")
    track = {"id": "x1", "kind": "external", "file": "Subbed.srt", "supported": True}
    media_id = add_video("Subbed", subtitle_tracks=[track])
    try:
        monkeypatch.setattr(streamer, "_subtitle_slots", threading.BoundedSemaphore(1))
        streamer._subtitle_slots.acquire()  # every slot busy
        assert admin.get(f"/api/media/{media_id}/subtitles/x1.vtt").status_code == 503
        streamer._subtitle_slots.release()
        answer = admin.get(f"/api/media/{media_id}/subtitles/x1.vtt")
        assert answer.status_code == 200, answer.text
        assert "Hello" in answer.text
    finally:
        (media / "Subbed.mp4").unlink()
        (media / "Subbed.srt").unlink()


def test_search_marks_online_titles_in_the_library_or_requested(admin, monkeypatch):
    """TMDB results are checked against the library and requests in a few queries for the whole list."""
    from datetime import UTC, datetime

    from app import metadata
    from app.db import SessionLocal
    from app.models import MediaRequest

    add_video("Heat", tmdb_id=949, tmdb_type="movie", year=1995)  # matched to TMDB
    add_video("Arrival", year=2016)  # not matched yet: title + year
    add_video("Ronin")  # not matched, no year: any year counts
    add_video("Alien", year=1979)  # different year from the result below
    with SessionLocal() as db:
        now = datetime.now(UTC)
        db.add(MediaRequest(tmdb_id=1399, media_type="tv", title="Show", status="sent", created_at=now, updated_at=now))
        db.commit()
    results = [
        {"id": 949, "media_type": "movie", "title": "Heat", "release_date": "1995-12-15"},
        {"id": 329865, "media_type": "movie", "title": "ARRIVAL", "release_date": "2016-11-11"},
        {"id": 8195, "media_type": "movie", "title": "Ronin", "release_date": "1998-09-25"},
        {"id": 126889, "media_type": "movie", "title": "Alien", "release_date": "2017-05-09"},
        {"id": 1399, "media_type": "tv", "name": "Show", "first_air_date": "2011-04-17"},
        {"id": 949, "media_type": "tv", "name": "Heat", "first_air_date": ""},
    ]
    monkeypatch.setattr(metadata, "configured", lambda: True)
    monkeypatch.setattr(metadata.Tmdb, "__enter__", lambda self: self)
    monkeypatch.setattr(metadata.Tmdb, "__exit__", lambda self, *args: None)
    monkeypatch.setattr(metadata.Tmdb, "search_multi", lambda self, query: results)

    online = admin.get("/api/search", params={"q": "anything"}).json()["online"]
    assert [entry["in_library"] for entry in online] == [True, True, True, False, False, False]
    assert [entry["request"] is not None for entry in online] == [False, False, False, False, True, False]
    assert online[4]["title"] == "Show" and online[5]["year"] is None


def test_track_lists_come_per_video_not_in_the_library_list(admin):
    """Chapters and audio/subtitle tracks are fetched for the playing video only."""
    chapters = [{"title": "Intro", "start": 0.0, "end": 30.0}]
    audio = [{"index": 0, "language": "eng", "codec": "aac", "channels": 2, "title": None}]
    media_id = add_video("Tracked", chapters=chapters, audio_tracks=audio, subtitle_tracks=None)
    listed = admin.get("/api/media?version=2").json()[0]
    assert not {"chapters", "audio_tracks", "subtitle_tracks"} & listed.keys()
    tracks = admin.get(f"/api/media/{media_id}/tracks").json()
    assert tracks == {"media_id": media_id, "chapters": chapters, "audio_tracks": audio, "subtitle_tracks": []}
    assert admin.get("/api/media/999999/tracks").status_code == 404
    # A video whose file is gone is hidden here too, as in the library list.
    from datetime import UTC, datetime

    gone = add_video("Gone", missing_since=datetime.now(UTC))
    assert admin.get(f"/api/media/{gone}/tracks").status_code == 404


def test_watch_party_socket_needs_sign_in(client):
    """The Watch Party WebSocket closes with "sign in first" (4401) and sends no room state."""
    from starlette.websockets import WebSocketDisconnect

    from app.deps import CLOSE_NOT_SIGNED_IN

    with pytest.raises(WebSocketDisconnect) as closed:
        with client.websocket_connect(
            "ws://localhost/api/watchparty/ws/ABCDEF", headers={"Origin": FRONTEND_ORIGIN}
        ) as socket:
            socket.receive_json()
    assert closed.value.code == CLOSE_NOT_SIGNED_IN
