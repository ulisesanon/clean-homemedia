"""Watch history (Slice 3, ADR-001): one row per finish, so a title stays
"watched" when you start it again. Needs the test database (see conftest)."""

import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import func, select, update

from app import progress
from app.db import SessionLocal, init_db
from app.models import User, WatchHistory, WatchProgress
from tests.conftest import FRONTEND_ORIGIN, add_video

pytestmark = pytest.mark.usefixtures("empty_db")


def _save(client, media_id, position, session=None, seq=None):
    body = {"position_seconds": position}
    if session is not None:
        body.update(session_number=session, save_seq=seq)
    answer = client.put(f"/api/progress/{media_id}", json=body, headers={"Origin": FRONTEND_ORIGIN})
    assert answer.status_code == 200, answer.text
    return answer.json()


def _mark(client, media_id, watched):
    url = f"/api/media/{media_id}/watched"
    answer = client.put(url, json={"watched": watched}, headers={"Origin": FRONTEND_ORIGIN})
    assert answer.status_code == 200, answer.text
    return answer.json()


def _finishes(media_id) -> int:
    with SessionLocal() as db:
        return db.scalar(select(func.count()).select_from(WatchHistory).where(WatchHistory.media_id == media_id))


def _entry(client, media_id) -> dict:
    return next(i for i in client.get("/api/media?version=2").json() if i["id"] == media_id)


def _age_finishes(media_id, by: timedelta) -> None:
    """Pretend every finish of this video happened `by` earlier."""
    with SessionLocal() as db:
        db.execute(
            update(WatchHistory)
            .where(WatchHistory.media_id == media_id)
            .values(finished_at=WatchHistory.finished_at - by)
        )
        db.commit()


def _run_at_once(work, count: int = 5) -> None:
    """Run `work` in `count` threads at once; fail if any of them raised."""
    with ThreadPoolExecutor(count) as pool:
        for future in [pool.submit(work) for _ in range(count)]:
            future.result()


def test_a_finish_is_recorded_once_and_survives_a_restart(admin):
    media_id = add_video(duration_seconds=100.0)
    assert _entry(admin, media_id)["times_finished"] == 0
    _save(admin, media_id, 50)
    assert _finishes(media_id) == 0
    saved = _save(admin, media_id, 96)
    assert saved["completed"] is True and saved["times_finished"] == 1
    _save(admin, media_id, 100)  # still finished: not a second finish
    assert _finishes(media_id) == 1

    # Start it again: the play head says "in progress", the history still says watched.
    _save(admin, media_id, 5)
    entry = _entry(admin, media_id)
    assert entry["completed"] is False and entry["position_seconds"] == 5
    assert entry["times_finished"] == 1 and entry["last_finished_at"] is not None


def test_a_real_rewatch_counts_but_seeking_around_the_end_does_not(admin):
    media_id = add_video(duration_seconds=3600.0)
    _save(admin, media_id, 3500)
    _save(admin, media_id, 1000)  # seeked back...
    _save(admin, media_id, 3500)  # ...and forward again a moment later: the same finish
    assert _finishes(media_id) == 1

    _age_finishes(media_id, timedelta(hours=2))  # the first viewing was two hours ago
    _save(admin, media_id, 10)
    assert _save(admin, media_id, 3500)["times_finished"] == 2
    assert _entry(admin, media_id)["times_finished"] == 2


def test_an_ignored_late_save_records_no_finish(admin):
    media_id = add_video(duration_seconds=100.0)
    old_page = admin.post("/api/progress/session", headers={"Origin": FRONTEND_ORIGIN}).json()["session_number"]
    new_page = admin.post("/api/progress/session", headers={"Origin": FRONTEND_ORIGIN}).json()["session_number"]
    _save(admin, media_id, 30, new_page, 1)
    assert _save(admin, media_id, 99, old_page, 5)["completed"] is False  # the old page's late save: ignored
    assert _finishes(media_id) == 0


def test_two_saves_crossing_the_end_at_once_record_one_finish(admin):
    media_id = add_video(duration_seconds=100.0)
    with SessionLocal() as db:
        user_id = db.scalar(select(User.id))
    with SessionLocal() as db:
        progress.save_progress(db, user_id, media_id, 10)
    start = threading.Barrier(5)

    def finish():
        start.wait()
        with SessionLocal() as db:
            progress.save_progress(db, user_id, media_id, 97)

    _run_at_once(finish)
    assert _finishes(media_id) == 1


def test_mark_watched_and_unwatched_by_hand(admin):
    media_id = add_video()
    marked = _mark(admin, media_id, True)
    assert marked["times_finished"] == 1
    assert marked["completed"] is True and marked["position_seconds"] == 100  # the answer shows the saved row
    assert _mark(admin, media_id, True)["times_finished"] == 1  # already marked: no second finish
    _age_finishes(media_id, timedelta(days=1))
    _save(admin, media_id, 20)  # started again (a rewatch)
    assert _mark(admin, media_id, True)["times_finished"] == 2  # marked finished again by hand

    # "Mark as unwatched" means never seen: progress and every finish go.
    cleared = _mark(admin, media_id, False)
    assert cleared["times_finished"] == 0 and cleared["position_seconds"] == 0
    assert _finishes(media_id) == 0
    assert _entry(admin, media_id)["times_finished"] == 0


def test_titles_finished_before_the_history_existed_are_filled_in_once(admin):
    finished = add_video("Finished film")
    started = add_video("Started film")
    when = datetime(2026, 1, 2, tzinfo=UTC)
    with SessionLocal() as db:
        user_id = db.scalar(select(User.id))
        for media_id, completed in [(finished, True), (started, False)]:
            db.add(
                WatchProgress(
                    user_id=user_id,
                    media_id=media_id,
                    position_seconds=99 if completed else 10,
                    completed=completed,
                    updated_at=when,
                )
            )
        db.commit()
    init_db(attempts=1)
    init_db(attempts=1)  # runs at every start: adds nothing the second time
    assert _finishes(finished) == 1 and _finishes(started) == 0
    entry = _entry(admin, finished)
    assert entry["times_finished"] == 1
    assert datetime.fromisoformat(entry["last_finished_at"]) == when


def test_two_first_mark_watched_clicks_at_once_record_one_finish(admin):
    media_id = add_video()  # never played: no progress row to lock yet
    with SessionLocal() as db:
        user_id = db.scalar(select(User.id))
    start = threading.Barrier(5)

    def mark():
        start.wait()
        with SessionLocal() as db:
            progress.set_watched(db, user_id, media_id, True)

    _run_at_once(mark)
    assert _finishes(media_id) == 1


def test_the_first_account_gets_finishes_saved_before_accounts_existed(client):
    from app import auth

    media_id = add_video()
    with SessionLocal() as db:
        db.add(
            WatchProgress(
                user_id=None, media_id=media_id, position_seconds=99, completed=True, updated_at=datetime.now(UTC)
            )
        )
        db.commit()
    answer = client.post(
        "/api/auth/setup",
        json={"username": "ulises", "password": "correct horse battery", "setup_code": auth.SETUP_CODE},
        headers={"Origin": FRONTEND_ORIGIN},
    )
    assert answer.status_code == 201, answer.text
    assert _entry(client, media_id)["times_finished"] == 1  # at once, not only after a restart
