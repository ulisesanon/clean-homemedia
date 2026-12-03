"""The media server's backend: the program the web player talks to.

For Slice 1 it only answers one question, "are you alive?", at /health.
The catalog, streaming and watch progress get added here in later steps.
"""

import os

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

# Settings come from environment variables set in docker-compose.yml.
# If one is missing, we fall back to a safe default.
#   TRANSCODE_HW_ACCEL: which graphics hardware FFmpeg may use to convert video.
#                       "none" on the Mac (containers can't use its GPU).
#   MEDIA_DIR:          the folder inside the container where your videos are.
TRANSCODE_HW_ACCEL = os.environ.get("TRANSCODE_HW_ACCEL", "none")
MEDIA_DIR = os.environ.get("MEDIA_DIR", "/media")

app = FastAPI(title="Media Server")

# The web page runs on port 3000 and the backend on port 8000. Browsers treat
# those as different websites and block the page from reading the backend's
# answers unless the backend says it's allowed ("CORS"). These are the only
# two addresses allowed, both for local development on your own computer.
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000", "http://127.0.0.1:3000"],
    allow_methods=["GET"],
    allow_headers=["*"],
)


@app.get("/health")
def health() -> dict:
    """Quick "I'm alive" check.

    Docker calls this every few seconds to decide whether the backend is
    healthy, and the web page calls it to show the backend's status. It only
    reads settings: it never touches the database or your files, so it is
    always fast.
    """
    return {
        "status": "ok",
        "transcode_hw_accel": TRANSCODE_HW_ACCEL,
        "media_dir": MEDIA_DIR,
    }
