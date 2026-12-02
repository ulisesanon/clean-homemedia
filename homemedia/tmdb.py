"""Movie and show details from TMDB (themoviedb.org): descriptions, cast,
ratings, posters, backdrops, title logos and poster colours.

The API key lives only in /etc/homemedia/config.toml on the server
(`tmdb_api_key`). It is never logged: errors are reported without the URL.
Without a key, everything still works; titles just have no artwork and use
coloured blocks instead.

Images are downloaded once, kept in <data_dir>/cache/art, and resized there,
so the apps never contact TMDB themselves.
"""

from __future__ import annotations

import colorsys
import hashlib
import io
import json
import logging
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from . import db
from .fileutil import write_atomic
from .videos import show_id

log = logging.getLogger("homemedia.tmdb")

API = "https://api.themoviedb.org/3"
IMAGES = "https://image.tmdb.org/t/p/original"
ART_WIDTHS = (92, 154, 185, 342, 500, 640, 780, 1280, 1920)
RETRY_NOT_FOUND = 7 * 86400   # look again a week later (TMDB may have added it)
RETRY_ERROR = 3600            # network trouble: try again within the hour

# US certificates, grouped into the three levels the app uses.
RATINGS = {
    "G": "family", "PG": "family", "TV-Y": "family", "TV-Y7": "family", "TV-Y7-FV": "family",
    "TV-G": "family", "TV-PG": "family",
    "PG-13": "teen", "TV-14": "teen",
    "R": "adult", "NC-17": "adult", "TV-MA": "adult",
}


class TMDBError(Exception):
    pass


class TMDB:
    """Minimal TMDB client. Tests swap in a fake with the same two methods."""

    def __init__(self, key: str, language: str = "en-US"):
        self.key = key
        self.language = language

    def _open(self, url: str, headers: dict) -> bytes:
        req = urllib.request.Request(url, headers={"Accept": "application/json", **headers})
        try:
            with urllib.request.urlopen(req, timeout=20) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            # Only the status: the URL may contain the key.
            raise TMDBError(f"TMDB answered {e.code}") from None
        except (urllib.error.URLError, OSError) as e:
            raise TMDBError(f"Couldn't reach TMDB ({type(e).__name__})") from None

    def get(self, path: str, **params) -> dict:
        headers = {}
        params = {"language": self.language, **params}
        if self.key.startswith("eyJ"):  # v4 read access token
            headers["Authorization"] = f"Bearer {self.key}"
        else:                           # v3 API key
            params["api_key"] = self.key
        url = f"{API}{path}?{urllib.parse.urlencode(params)}"
        try:
            return json.loads(self._open(url, headers))
        except ValueError:
            raise TMDBError("TMDB sent something that isn't JSON") from None

    def image(self, path: str) -> bytes:
        return self._open(IMAGES + path, {})


# ---------------------------------------------------------------- colours

def _hex(rgb) -> str:
    return "#{:02X}{:02X}{:02X}".format(*(max(0, min(255, int(c))) for c in rgb))


def _luminance(rgb) -> float:
    def ch(c):
        c = c / 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4
    r, g, b = rgb
    return 0.2126 * ch(r) + 0.7152 * ch(g) + 0.0722 * ch(b)


def colors_from_rgb(rgb) -> dict:
    """bg = the poster's main colour, fg = readable text on it, tint = dark page background."""
    fg = (27, 22, 8) if _luminance(rgb) > 0.22 else (243, 241, 236)
    h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
    tint = colorsys.hls_to_rgb(h, 0.13, min(s, 0.45))
    return {"bg": _hex(rgb), "fg": _hex(fg), "tint": _hex(c * 255 for c in tint)}


def colors_from_image(data: bytes) -> dict | None:
    try:
        from PIL import Image
        with Image.open(io.BytesIO(data)) as im:
            small = im.convert("RGB").resize((24, 36))
            # The most common colour among fairly saturated pixels; plain average as a fallback.
            counts: dict[tuple, int] = {}
            raw = small.tobytes()
            pixels = [tuple(raw[i:i + 3]) for i in range(0, len(raw), 3)]
            for r, g, b in pixels:
                h, l, s = colorsys.rgb_to_hls(r / 255, g / 255, b / 255)
                if 0.15 < l < 0.85 and s > 0.25:
                    key = (r // 32, g // 32, b // 32)
                    counts[key] = counts.get(key, 0) + 1
            if counts:
                best = max(counts, key=counts.get)
                group = [p for p in pixels if (p[0] // 32, p[1] // 32, p[2] // 32) == best]
            else:
                group = pixels
            avg = tuple(sum(p[i] for p in group) / len(group) for i in range(3))
            return colors_from_rgb(avg)
    except Exception:
        return None


def colors_for_title(title: str) -> dict:
    """Stable colours for a title with no poster (so the colour block doesn't change)."""
    h = int(hashlib.sha1((title or "").lower().encode()).hexdigest()[:4], 16) / 0xFFFF
    rgb = colorsys.hls_to_rgb(h, 0.55, 0.55)
    return colors_from_rgb(tuple(c * 255 for c in rgb))


# ---------------------------------------------------------------- picking things out of TMDB answers

def _pick_logo(images: dict) -> str | None:
    logos = (images or {}).get("logos") or []
    for lang in ("en", None):
        for logo in logos:
            if logo.get("iso_639_1") == lang and logo.get("file_path"):
                return logo["file_path"]
    return logos[0].get("file_path") if logos else None


def _movie_rating(detail: dict) -> str | None:
    for country in (detail.get("release_dates") or {}).get("results", []):
        if country.get("iso_3166_1") == "US":
            for rel in country.get("release_dates", []):
                if RATINGS.get(rel.get("certification", "").strip()):
                    return RATINGS[rel["certification"].strip()]
    return None


def _tv_rating(detail: dict) -> str | None:
    for country in (detail.get("content_ratings") or {}).get("results", []):
        if country.get("iso_3166_1") == "US":
            return RATINGS.get((country.get("rating") or "").strip())
    return None


def _people(credits: dict, kind: str) -> tuple[list, list]:
    credits = credits or {}
    crew = credits.get("crew") or []
    if kind == "movie":
        directors = [c for c in crew if c.get("job") == "Director"]
    else:
        directors = [c for c in crew if c.get("job") in ("Director", "Executive Producer")][:2]
    cast = (credits.get("cast") or [])[:12]
    as_list = lambda people: [{"name": p["name"], "person": f"pe{p['id']}"} for p in people if p.get("name")]
    return as_list(directors[:3]), as_list(cast)


def _year(date: str | None) -> int | None:
    try:
        return int((date or "")[:4])
    except ValueError:
        return None


# ---------------------------------------------------------------- the background fetcher

class Metadata:
    """Fills the metadata tables for new videos, a little at a time, in the background."""

    def __init__(self, cfg, client=None):
        self.cfg = cfg
        self.client = client if client is not None else (TMDB(cfg.tmdb_api_key, cfg.tmdb_language)
                                                          if cfg.tmdb_api_key else None)
        self.art_dir = cfg.cache_dir / "art"
        self.lock = threading.Lock()
        self._art_lock = threading.Lock()

    # -- which items need looking up
    def _wanted(self, conn) -> list[dict]:
        items = []
        for r in conn.execute("SELECT id, title, year FROM videos WHERE kind IN ('movie', 'unknown')"):
            items.append({"item_id": r["id"], "kind": "movie", "title": r["title"], "year": r["year"]})
        for r in conn.execute("SELECT show, MIN(year) AS year FROM videos WHERE kind = 'episode' "
                              "AND show IS NOT NULL GROUP BY LOWER(show)"):
            items.append({"item_id": show_id(r["show"]), "kind": "show", "title": r["show"], "year": r["year"]})
        return items

    def _due(self, row, query: str) -> bool:
        if row is None or row["query"] != query:
            return True
        age = time.time() - row["fetched"]
        return (row["status"] == "not_found" and age > RETRY_NOT_FOUND) or (
            row["status"] == "error" and age > RETRY_ERROR)

    def refresh(self) -> None:
        """Look up everything that's new or due a retry. Safe to call often."""
        if not self.lock.acquire(blocking=False):
            return
        conn = db.connect(self.cfg.db_path)
        try:
            # Without a key, record nothing: adding a key later then looks
            # everything up straight away instead of a week later.
            for item in self._wanted(conn) if self.client is not None else []:
                query = json.dumps([item["kind"], item["title"], item["year"]])
                row = conn.execute("SELECT query, status, fetched FROM metadata WHERE item_id = ?",
                                   (item["item_id"],)).fetchone()
                if not self._due(row, query):
                    continue
                self._store(conn, item, query)
            # Forget details for files that are gone.
            conn.execute("DELETE FROM metadata WHERE item_id LIKE 'vi%' AND item_id NOT IN (SELECT id FROM videos)")
            conn.execute("DELETE FROM episode_meta WHERE video_id NOT IN (SELECT id FROM videos)")
            conn.commit()
        except Exception:
            log.exception("Fetching TMDB details failed")
        finally:
            conn.close()
            self.lock.release()

    def _store(self, conn, item: dict, query: str) -> None:
        base = {"item_id": item["item_id"], "query": query, "fetched": time.time(),
                "title": item["title"], "year": item["year"]}
        try:
            data = {**base, **self._lookup(item)}
        except TMDBError as e:
            log.warning("TMDB lookup for %r failed: %s", item["title"], e)
            data = {**base, "status": "error"}
        except Exception:
            # An odd answer for one title (missing fields, a dropped connection
            # mid-download...) must not stop every title after it.
            log.exception("TMDB lookup for %r failed", item["title"])
            data = {**base, "status": "error"}
        if not data.get("colors"):
            data["colors"] = json.dumps(colors_for_title(data.get("title") or item["title"]))
        cols = ["item_id", "query", "status", "fetched", "tmdb_id", "imdb_id", "title", "year", "overview",
                "runtime", "rating", "genres", "directors", "cast_list", "poster", "backdrop", "logo", "colors"]
        conn.execute(
            f"INSERT OR REPLACE INTO metadata ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})",
            [data.get(c) for c in cols],
        )
        conn.commit()

    def _lookup(self, item: dict) -> dict:
        kind = item["kind"]
        params = {"query": item["title"] or ""}
        if item["year"]:
            params["year" if kind == "movie" else "first_air_date_year"] = item["year"]
        found = self.client.get("/search/movie" if kind == "movie" else "/search/tv", **params)
        results = found.get("results") or []
        if not results and item["year"]:  # the year in a file name is sometimes off by one
            params.pop("year", None)
            params.pop("first_air_date_year", None)
            results = self.client.get("/search/movie" if kind == "movie" else "/search/tv", **params).get("results") or []
        if not results:
            return {"status": "not_found"}
        tid = results[0]["id"]
        if kind == "movie":
            d = self.client.get(f"/movie/{tid}", append_to_response="credits,release_dates,images,external_ids",
                                include_image_language="en,null")
            title, year, runtime, rating = d.get("title"), _year(d.get("release_date")), d.get("runtime"), _movie_rating(d)
        else:
            d = self.client.get(f"/tv/{tid}", append_to_response="credits,content_ratings,images,external_ids",
                                include_image_language="en,null")
            title, year, rating = d.get("name"), _year(d.get("first_air_date")), _tv_rating(d)
            runtime = None
        directors, cast = _people(d.get("credits"), kind)
        imdb = d.get("imdb_id") or (d.get("external_ids") or {}).get("imdb_id")
        colors = None
        if d.get("poster_path"):
            data = self._original(d["poster_path"])
            colors = colors_from_image(data) if data else None
        if kind == "show":
            self._episodes(tid, item["title"])
        return {
            "status": "ok", "tmdb_id": tid, "imdb_id": imdb, "title": title or item["title"],
            "year": year or item["year"], "overview": d.get("overview") or None,
            "runtime": runtime * 60 if runtime else None, "rating": rating,
            "genres": json.dumps([g["name"] for g in d.get("genres") or []]),
            "directors": json.dumps(directors), "cast_list": json.dumps(cast),
            "poster": d.get("poster_path"), "backdrop": d.get("backdrop_path"),
            "logo": _pick_logo(d.get("images")), "colors": json.dumps(colors) if colors else None,
        }

    def _episodes(self, tid: int, show: str) -> None:
        conn = db.connect(self.cfg.db_path)
        try:
            eps = conn.execute("SELECT id, season, episode FROM videos WHERE kind = 'episode' AND LOWER(show) = LOWER(?)",
                               (show,)).fetchall()
            for season in sorted({e["season"] for e in eps}):
                try:
                    data = self.client.get(f"/tv/{tid}/season/{season}")
                except TMDBError as e:
                    log.warning("TMDB season %s of %r failed: %s", season, show, e)
                    continue
                by_num = {e.get("episode_number"): e for e in data.get("episodes") or []}
                for ep in eps:
                    if ep["season"] != season or ep["episode"] not in by_num:
                        continue
                    t = by_num[ep["episode"]]
                    conn.execute(
                        "INSERT OR REPLACE INTO episode_meta (video_id, title, overview, runtime, still) VALUES (?,?,?,?,?)",
                        (ep["id"], t.get("name"), t.get("overview"),
                         t["runtime"] * 60 if t.get("runtime") else None, t.get("still_path")),
                    )
            conn.commit()
        finally:
            conn.close()

    # -- images
    def _original(self, tmdb_path: str) -> bytes | None:
        """The full-size image, downloaded once and kept."""
        name = tmdb_path.strip("/").replace("/", "_")
        if not name or ".." in name:
            return None
        path = self.art_dir / "original" / name
        if path.is_file():
            return path.read_bytes()
        if self.client is None:
            return None
        try:
            data = self.client.image(tmdb_path)
        except TMDBError as e:
            log.warning("Downloading artwork failed: %s", e)
            return None
        write_atomic(path, data)  # safe if two people open the same new poster at once
        return data

    def resized(self, tmdb_path: str, width: int) -> tuple[Path, str] | None:
        """A cached copy of the image at (at least) the requested width: (file, content type)."""
        width = next((w for w in ART_WIDTHS if w >= width), ART_WIDTHS[-1])
        name = tmdb_path.strip("/").replace("/", "_")
        if not name or ".." in name:
            return None
        is_png = name.lower().endswith(".png")  # title logos keep their transparency
        out = self.art_dir / str(width) / (Path(name).stem + (".png" if is_png else ".jpg"))
        ctype = "image/png" if is_png else "image/jpeg"
        if out.is_file():
            return out, ctype
        data = self._original(tmdb_path)
        if not data:
            return None
        with self._art_lock:
            try:
                from PIL import Image
                with Image.open(io.BytesIO(data)) as im:
                    if im.width > width:
                        # reducing_gap lets JPEGs decode at reduced size first (less memory).
                        im.thumbnail((width, im.height), Image.LANCZOS, reducing_gap=2.0)
                    buf = io.BytesIO()
                    if is_png:
                        im.save(buf, "PNG", optimize=True)
                    else:
                        im.convert("RGB").save(buf, "JPEG", quality=85, progressive=True)
                write_atomic(out, buf.getvalue())
            except Exception:
                log.exception("Resizing artwork failed")
                return None
        return out, ctype
