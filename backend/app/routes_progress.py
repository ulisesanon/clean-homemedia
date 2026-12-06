"""Watch progress: where each person stopped in a video (see progress.py).

- POST /api/progress/session   A new playback session number (for ordering saves).
- GET  /api/progress/{id}      Where playback stopped in a video.
- PUT  /api/progress/{id}      Save where playback is now.
"""

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.orm import Session

from app import progress
from app.db import get_db
from app.deps import MediaId, User, viewable_item

router = APIRouter()


class ProgressIn(BaseModel):
    """What the player sends when it saves progress.

    Field(ge=0) refuses negative numbers (HTTP 422), and allow_inf_nan=False
    refuses "not a number" values.
    """

    model_config = ConfigDict(allow_inf_nan=False)

    position_seconds: float = Field(ge=0, description="How far in, in seconds")
    duration_seconds: float | None = Field(
        default=None, gt=0, description="The video's length as the player sees it (used if the catalog doesn't know)"
    )
    # Save ordering (see progress.save_progress): the playback session number
    # the server handed this page (POST /api/progress/session), and a save
    # number counting up within it.
    session_number: int | None = Field(default=None, ge=1, le=2**63 - 1, description="From POST /api/progress/session")
    save_seq: int | None = Field(
        default=None, ge=1, le=2**53, description="Save number within the session (1, 2, 3, ...)"
    )


class ProgressOut(BaseModel):
    media_id: int
    position_seconds: float
    duration_seconds: float | None
    completed: bool
    updated_at: datetime | None
    # From watch_history: finishes so far (a rewatch keeps the old ones).
    times_finished: int = 0
    last_finished_at: datetime | None = None


def _progress_or_404(action, *args) -> dict:
    try:
        return action(*args)
    except progress.MediaNotFound as error:
        raise HTTPException(status_code=404, detail="No video with that id in the catalog.") from error


@router.post("/api/progress/session")
def new_playback_session(db: Session = Depends(get_db)) -> dict:
    """Start a playback session: the player asks for one number when it starts.

    Numbers always increase, so the server can tell a newer page's saves
    from an older page's late ones (see progress.save_progress).
    """
    return {"session_number": progress.new_playback_session(db)}


@router.get("/api/progress/{media_id}", response_model=ProgressOut)
def get_progress(media_id: MediaId, user: User, db: Session = Depends(get_db)) -> dict:
    """Where you stopped in a video (position 0 if you never played it)."""
    viewable_item(db, user, media_id)
    return _progress_or_404(progress.get_progress, db, user.id, media_id)


@router.put("/api/progress/{media_id}", response_model=ProgressOut)
def save_progress(media_id: MediaId, body: ProgressIn, user: User, db: Session = Depends(get_db)) -> dict:
    """Save where playback is now. Marks the video finished at 95% or more.

    A save older than the stored one (a lower session number, or a lower save
    number in the same session) is ignored, and the stored, newer progress
    is returned instead.
    """
    viewable_item(db, user, media_id)
    return _progress_or_404(
        progress.save_progress,
        db,
        user.id,
        media_id,
        body.position_seconds,
        body.duration_seconds,
        body.session_number,
        body.save_seq,
    )
