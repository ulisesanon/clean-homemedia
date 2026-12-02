"""Video library: scans the videos folder and works out what each file is.

Infuse fetches posters and descriptions itself, but only if it can recognise
the file name. The scanner uses the same naming rules, so the status page can
point out files Infuse is likely to get wrong, before you find out on the couch.

Recognised layouts (the same ones Infuse, Plex and Jellyfin use):

    Movies/Inception (2010)/Inception (2010).mkv
    Movies/Inception.2010.1080p.BluRay.mkv
    TV Shows/The Office/Season 02/The Office - S02E05.mkv
    TV Shows/The Office/S02E05.mkv               (show name taken from the folder)
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import threading
from pathlib import Path

from . import db
from .scanner import now_iso

log = logging.getLogger("homemedia.videos")

VIDEO_EXTS = {
    "mkv", "mp4", "m4v", "mov", "avi", "wmv", "ts", "m2ts", "mts", "webm",
    "mpg", "mpeg", "flv", "vob", "iso", "3gp",
}
SUBTITLE_EXTS = {"srt", "ass", "ssa", "sub", "idx", "vtt", "sup"}

EPISODE_RES = [
    re.compile(r"[Ss](?P<season>\d{1,2})[ ._-]?[Ee](?P<episode>\d{1,3})"),
    re.compile(r"(?<![0-9])(?P<season>\d{1,2})x(?P<episode>\d{2,3})(?![0-9])"),
]
YEAR_RE = re.compile(r"(?<![0-9])(?P<year>19[0-9]{2}|20[0-9]{2})(?![0-9])")
SEASON_DIR_RE = re.compile(r"^(season|series|staffel|saison|temporada)[ ._-]*\d+$|^s\d{1,2}$", re.I)
# Tags that come after the title in scene-style names; everything from here on is dropped.
JUNK_RE = re.compile(
    r"[ ._\-\[(](2160p|1080p|720p|480p|4k|uhd|hdr|hdr10|dv|bluray|blu-ray|brrip|bdrip|"
    r"web-?dl|webrip|web|hdtv|dvdrip|dvd|remux|x264|x265|h\.?264|h\.?265|hevc|avc|"
    r"aac|ac3|dts|atmos|truehd|proper|repack|extended|unrated|imax)([ ._\-\])]|$)",
    re.I,
)


def video_id(relpath: str) -> str:
    return "vi" + hashlib.sha1(relpath.encode()).hexdigest()[:12]


def show_id(show: str) -> str:
    """Episodes of the same show (by name, ignoring case) share one show ID."""
    return "sh" + hashlib.sha1(show.strip().lower().encode()).hexdigest()[:12]


# What an iPhone (Safari's video player) can play directly, with no conversion.
DIRECT_CONTAINERS = {"mp4", "m4v", "mov"}
DIRECT_VIDEO = {"h264", "hevc"}
DIRECT_AUDIO = {"aac", "mp3", "ac3", "eac3", "alac"}
# Colour formats iPhones decode: 8-bit 4:2:0 H.264 only (High 10, 4:2:2 and
# 4:4:4 H.264 don't play), and 8- or 10-bit 4:2:0 HEVC.
DIRECT_PIX_FMTS = {
    "h264": {"yuv420p", "yuvj420p"},
    "hevc": {"yuv420p", "yuvj420p", "yuv420p10le"},
}
# ffprobe/ffmpeg may only open local files: a booby-trapped "video" (really a
# playlist) can't make them fetch addresses on the network.
PROTOCOLS = ["-protocol_whitelist", "file,pipe"]


def probe(path: Path) -> dict:
    """Read a file's format with ffprobe. Returns {} if ffprobe can't read it."""
    try:
        out = subprocess.run(
            ["ffprobe", "-v", "error", *PROTOCOLS, "-print_format", "json", "-show_format", "-show_streams",
             str(path)],
            capture_output=True, timeout=60, check=True, stdin=subprocess.DEVNULL,
        ).stdout
        return json.loads(out)
    except (OSError, subprocess.SubprocessError, ValueError):
        return {}


VIDEO_NAMES = {"h264": "H.264", "hevc": "HEVC", "av1": "AV1", "vp9": "VP9", "mpeg2video": "MPEG-2",
               "mpeg4": "MPEG-4", "vc1": "VC-1"}
AUDIO_NAMES = {"aac": "AAC", "ac3": "AC-3", "eac3": "E-AC-3", "dts": "DTS", "truehd": "TrueHD", "flac": "FLAC",
               "opus": "Opus", "mp3": "MP3", "alac": "ALAC", "vorbis": "Vorbis", "pcm_s16le": "PCM",
               "pcm_s24le": "PCM"}
LANGS = {"eng": ("en", "English"), "spa": ("es", "Spanish"), "fra": ("fr", "French"), "fre": ("fr", "French"),
         "deu": ("de", "German"), "ger": ("de", "German"), "ita": ("it", "Italian"), "por": ("pt", "Portuguese"),
         "jpn": ("ja", "Japanese"), "kor": ("ko", "Korean"), "zho": ("zh", "Chinese"), "chi": ("zh", "Chinese"),
         "rus": ("ru", "Russian"), "nld": ("nl", "Dutch"), "dut": ("nl", "Dutch"), "swe": ("sv", "Swedish"),
         "hin": ("hi", "Hindi"), "ara": ("ar", "Arabic"), "pol": ("pl", "Polish"), "tur": ("tr", "Turkish")}


GENERIC_HANDLERS = {"SoundHandler", "Core Media Audio", "GPAC ISO Audio Handler", "Mainconcept MP4 Sound Media Handler",
                    "ISO Media file produced by Google Inc.", ""}


def _channels(stream: dict) -> str | None:
    n = stream.get("channels")
    if not n:
        return None
    return {1: "1.0", 2: "2.0", 3: "2.1", 6: "5.1", 7: "6.1", 8: "7.1"}.get(n, f"{n}ch")


def _audio_label(stream: dict) -> str:
    name = AUDIO_NAMES.get(stream.get("codec_name"), (stream.get("codec_name") or "").upper())
    profile = stream.get("profile") or ""
    if stream.get("codec_name") == "dts" and profile.startswith("DTS-HD"):
        name = profile  # "DTS-HD MA", "DTS-HD HRA"
    return name


def _hdr(video: dict) -> str | None:
    if any("DOVI" in (d.get("side_data_type") or "") for d in video.get("side_data_list") or []):
        return "Dolby Vision"
    return {"smpte2084": "HDR10", "arib-std-b67": "HLG"}.get(video.get("color_transfer"))


def _audio_tracks(streams: list) -> list[dict]:
    tracks = []
    for n, s in enumerate((s for s in streams if s.get("codec_type") == "audio"), 1):
        tags = s.get("tags") or {}
        code = (tags.get("language") or "").lower()
        lang, language = LANGS.get(code, (code if len(code) == 2 else None, None))
        # MKV keeps a track name in "title"; MP4 in "handler_name" (often a
        # generic placeholder, which isn't a real name).
        title = tags.get("title") or tags.get("handler_name")
        if title in GENERIC_HANDLERS:
            title = None
        label = " · ".join(x for x in (language, title) if x) or f"Track {n}"
        detail = " ".join(x for x in (_audio_label(s), _channels(s)) if x)
        track = {"id": f"a{n}", "label": label, "lang": lang, "detail": detail}
        if (s.get("disposition") or {}).get("default"):
            track["default"] = True
        tracks.append(track)
    return tracks


def media_info(path: Path) -> dict:
    """Duration, codecs and whether the iPhone can play the file as it is."""
    info = probe(path)
    if not info:
        # ffprobe failed (timeout, file still copying, drive hiccup): unknown, not
        # "unplayable", so the next scan tries again.
        return {"duration": None, "container": path.suffix.lower().lstrip("."), "vcodec": None,
                "acodec": None, "playable": None, "width": None, "height": None, "hdr": None,
                "audio_label": None, "audio_channels": None, "audio_tracks": None}
    streams = info.get("streams") or []
    video = next((s for s in streams if s.get("codec_type") == "video"
                  and not (s.get("disposition") or {}).get("attached_pic")), None)
    audio = next((s for s in streams if s.get("codec_type") == "audio"), None)
    try:
        duration = float((info.get("format") or {}).get("duration") or 0) or None
    except ValueError:
        duration = None
    ext = path.suffix.lower().lstrip(".")
    vcodec = video.get("codec_name") if video else None
    acodec = audio.get("codec_name") if audio else None
    playable = (
        ext in DIRECT_CONTAINERS
        and "mp4" in (info.get("format") or {}).get("format_name", "")
        and vcodec in DIRECT_VIDEO
        and video.get("pix_fmt") in DIRECT_PIX_FMTS[vcodec]
        # Safari only plays HEVC tagged "hvc1"; "hev1" files need repackaging (stage 2).
        and (vcodec != "hevc" or video.get("codec_tag_string") == "hvc1")
        and (audio is None or acodec in DIRECT_AUDIO)
    )
    return {"duration": duration, "container": ext, "vcodec": vcodec, "acodec": acodec,
            "playable": int(playable),
            "width": video.get("width") if video else None, "height": video.get("height") if video else None,
            "hdr": _hdr(video) if video else None,
            "audio_label": _audio_label(audio) if audio else None,
            "audio_channels": _channels(audio) if audio else None,
            "audio_tracks": json.dumps(_audio_tracks(streams))}


def _clean(text: str) -> str:
    text = text.replace(".", " ").replace("_", " ")
    text = re.sub(r"\s+", " ", text).strip(" -")
    # Drop brackets left dangling at either end ("Show (" or "[1080p"), but keep
    # balanced ones that are part of the name, like "The Office (US)".
    while text and text[-1] in "([" :
        text = text[:-1].strip(" -")
    while text and text[0] in ")]":
        text = text[1:].strip(" -")
    while text.endswith(")") and text.count(")") > text.count("("):
        text = text[:-1].strip(" -")
    while text.endswith("]") and text.count("]") > text.count("["):
        text = text[:-1].strip(" -")
    while text.startswith("(") and text.count("(") > text.count(")"):
        text = text[1:].strip(" -")
    while text.startswith("[") and text.count("[") > text.count("]"):
        text = text[1:].strip(" -")
    return text


def parse(relpath: str) -> dict:
    """Work out whether a file is a movie or an episode, and its title/year/etc.

    Returns a dict with kind = "movie" | "episode" | "unknown" and a `problem`
    string (or None) explaining what Infuse is likely to struggle with.
    """
    parts = Path(relpath).parts
    stem = Path(relpath).stem
    folders = list(parts[:-1])

    # --- TV episode? ---
    for rx in EPISODE_RES:
        m = rx.search(stem)
        if m:
            season, episode = int(m["season"]), int(m["episode"])
            show = _clean(stem[: m.start()])
            if not show:
                # "S02E05.mkv" — take the show name from the folders above.
                for folder in reversed(folders):
                    if not SEASON_DIR_RE.match(folder) and folder.lower() not in ("tv", "tv shows", "shows", "series"):
                        show = _clean(folder)
                        break
            year = None
            ym = YEAR_RE.search(show) if show else None
            if ym:
                year = int(ym["year"])
                show = _clean(show[: ym.start()]) or show
            title = _clean(stem[m.end():]) or None
            if title:
                title = JUNK_RE.split(title)[0].strip() or None
            return {
                "kind": "episode", "show": show or None, "season": season, "episode": episode,
                "title": title, "year": year,
                "problem": None if show else "Couldn't tell which show this episode belongs to. "
                                               "Put it in a folder named after the show.",
            }

    # --- Movie? ---
    # Prefer the file name; fall back to the folder name ("Inception (2010)/movie.mkv").
    for candidate in [stem] + list(reversed(folders))[:1]:
        # Use the last year in the name: "Blade Runner 2049 (2017)", "2001 A Space Odyssey (1968)".
        matches = [m for m in YEAR_RE.finditer(candidate) if m.start() > 0]
        m = matches[-1] if matches else None
        if m:
            title = _clean(candidate[: m.start()])
            if title:
                return {"kind": "movie", "title": title, "year": int(m["year"]),
                        "show": None, "season": None, "episode": None, "problem": None}

    title = _clean(JUNK_RE.split(stem)[0]) or stem
    in_tv_folder = any(f.lower() in ("tv", "tv shows", "shows", "series") for f in folders)
    problem = (
        "Looks like a TV episode but has no season/episode number. Rename it like "
        "'Show Name - S01E02'."
        if in_tv_folder else
        f"No year in the name, so Infuse may pick the wrong movie. Rename it like '{title} (YEAR)'."
    )
    return {"kind": "unknown", "title": title, "year": None,
            "show": None, "season": None, "episode": None, "problem": problem}


class VideoScanner:
    def __init__(self, videos_dir: Path, db_path: Path):
        self.videos_dir = videos_dir
        self.db_path = db_path
        self.lock = threading.Lock()
        self.scanning = False
        self.after_scan = []  # callbacks run after each scan (e.g. fetch TMDB details)

    def scan(self) -> None:
        if not self.lock.acquire(blocking=False):
            return
        try:
            self.scanning = True
            self._scan()
        except Exception:
            log.exception("Video scan failed")
        finally:
            self.scanning = False
            self.lock.release()
        for callback in self.after_scan:
            try:
                callback()
            except Exception:
                log.exception("After-scan step failed")

    def _scan(self) -> None:
        if not self.videos_dir.is_dir():
            log.warning("Videos folder %s does not exist", self.videos_dir)
            return
        conn = db.connect(self.db_path)
        try:
            known = {r["path"]: r["mtime"] for r in conn.execute("SELECT path, mtime FROM videos")}
            # Files whose last check failed are checked again even if unchanged.
            retry = {r["path"] for r in conn.execute("SELECT path FROM videos WHERE playable IS NULL")}
            seen: set[str] = set()
            created = now_iso()
            for root, dirs, files in os.walk(self.videos_dir):
                dirs[:] = [d for d in dirs if not d.startswith(".")]
                names = set(files)
                for name in files:
                    if name.startswith("."):
                        continue
                    ext = os.path.splitext(name)[1].lower().lstrip(".")
                    if ext not in VIDEO_EXTS:
                        continue
                    if "sample" in name.lower() and os.path.getsize(os.path.join(root, name)) < 200_000_000:
                        continue
                    path = Path(root) / name
                    rel = path.relative_to(self.videos_dir).as_posix()
                    seen.add(rel)
                    st = path.stat()
                    stem = os.path.splitext(name)[0]
                    has_subs = any(
                        n.startswith(stem) and os.path.splitext(n)[1].lower().lstrip(".") in SUBTITLE_EXTS
                        for n in names
                    )
                    if known.get(rel) == st.st_mtime and rel not in retry:
                        conn.execute("UPDATE videos SET has_subs = ? WHERE path = ? AND has_subs != ?",
                                     (int(has_subs), rel, int(has_subs)))
                        continue
                    # Save what's done so far before the slow part: ffprobe can take
                    # seconds per file, and holding the database lock that long would
                    # make the app wait (or fail) to save watch progress.
                    conn.commit()
                    info = parse(rel)
                    info.update(media_info(path))
                    conn.execute(
                        """
                        INSERT INTO videos (id, path, mtime, size, kind, title, year, show, season,
                                            episode, problem, has_subs, created, duration,
                                            container, vcodec, acodec, playable, width, height, hdr,
                                            audio_label, audio_channels, audio_tracks)
                        VALUES (:id, :path, :mtime, :size, :kind, :title, :year, :show, :season,
                                :episode, :problem, :has_subs, :created, :duration,
                                :container, :vcodec, :acodec, :playable, :width, :height, :hdr,
                                :audio_label, :audio_channels, :audio_tracks)
                        ON CONFLICT(id) DO UPDATE SET
                            mtime=excluded.mtime, size=excluded.size, kind=excluded.kind,
                            title=excluded.title, year=excluded.year, show=excluded.show,
                            season=excluded.season, episode=excluded.episode,
                            problem=excluded.problem, has_subs=excluded.has_subs,
                            duration=excluded.duration, container=excluded.container,
                            vcodec=excluded.vcodec, acodec=excluded.acodec,
                            playable=excluded.playable, width=excluded.width, height=excluded.height,
                            hdr=excluded.hdr, audio_label=excluded.audio_label,
                            audio_channels=excluded.audio_channels, audio_tracks=excluded.audio_tracks
                        """,
                        {"id": video_id(rel), "path": rel, "mtime": st.st_mtime, "size": st.st_size,
                         "has_subs": int(has_subs), "created": created, **info},
                    )
                    conn.commit()
            conn.commit()
            if not seen and known:
                log.warning("No videos found in %s, but the library has %d. Is the drive "
                            "connected? Keeping the library as it is.", self.videos_dir, len(known))
                return
            for rel in known:
                if rel not in seen:
                    conn.execute("DELETE FROM videos WHERE path = ?", (rel,))
            conn.commit()
            log.info("Video scan finished (%d files)", len(seen))
        finally:
            conn.close()
