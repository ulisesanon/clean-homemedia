"""Builds what the app shows (Home, Library, title pages) from the database.

A "title" is either a movie (one video file, ID `vi…`) or a show (all
episodes with the same show name, ID `sh…`). Files whose names couldn't be
recognised are listed as movies under the name taken from the file.

Kids profiles only ever see family-rated titles. A title's rating comes from,
in order:
  1. the admin, if they set one (PUT /api/admin/titles/{id}/rating),
  2. a folder named "Family" anywhere above the file (a show counts when all
     its episodes are in one): family,
  3. TMDB: family for G, PG, TV-Y, TV-Y7, TV-G, TV-PG.
Titles with no known rating are hidden from kids.
"""

from __future__ import annotations

import json
import time
from collections import Counter

from .scanner import sort_name
from .videos import show_id

NEW_DAYS = 14
RATINGS = ("family", "teen", "adult")


RESOLUTIONS = ("4k", "1080p", "720p", "sd")


def picture_height(v) -> int | None:
    """Vertical size, counting wide films by their width (1920x800 is a 1080p film)."""
    if not v["height"]:
        return None
    return max(v["height"], round((v["width"] or 0) * 9 / 16))


def resolution_bucket(height: int | None) -> str | None:
    if not height:
        return None
    return "4k" if height >= 2000 else "1080p" if height >= 1000 else "720p" if height >= 700 else "sd"


def tech_of(videos: list) -> dict | None:
    """Technical details for one file, or the most common values across a show's episodes."""
    from .videos import VIDEO_NAMES
    rows = []
    for v in videos:
        h = picture_height(v)
        rows.append({
            "resolution": f"{h}p" if h else None, "hdr": v["hdr"],
            "video_codec": VIDEO_NAMES.get(v["vcodec"], (v["vcodec"] or "").upper() or None),
            "audio_codec": v["audio_label"], "audio_channels": v["audio_channels"],
            "container": (v["container"] or "").upper() or None,
        })
    if not rows or not any(any(r.values()) for r in rows):
        return None
    tech = {}
    for key in rows[0]:
        values = [r[key] for r in rows if r[key]]
        tech[key] = Counter(values).most_common(1)[0][0] if values else None
    tech["size"] = sum(v["size"] or 0 for v in videos)  # a show: all its episodes together
    return tech


def in_family_folder(relpath: str) -> bool:
    """True if any folder above the file is called "Family" (any capitalisation)."""
    return any(part.lower() == "family" for part in relpath.split("/")[:-1])
WATCHED_AT = 0.95


def _json(value, default):
    try:
        return json.loads(value) if value else default
    except ValueError:
        return default


def time_left(seconds: float, duration: float) -> str:
    left = max(0, int(duration - seconds))
    h, m = divmod(round(left / 60), 60)
    if h:
        return f"{h}h {m}m left" if m else f"{h}h left"
    return f"{max(1, m)} min left"


def art_url(item_id: str, kind: str, width: int, present) -> str | None:
    return f"/api/art/{item_id}/{kind}?w={width}" if present else None


class Library:
    def __init__(self, conn, profile):
        self.conn = conn
        self.profile = profile
        self.kids = profile["kind"] == "kids"
        self._titles: dict | None = None
        self._episodes: dict | None = None

    # ------------------------------------------------------------ loading
    def _load(self) -> None:
        if self._titles is not None:
            return
        meta = {r["item_id"]: r for r in self.conn.execute("SELECT * FROM metadata")}
        epmeta = {r["video_id"]: r for r in self.conn.execute("SELECT * FROM episode_meta")}
        overrides = {r["item_id"]: r["rating"] for r in self.conn.execute("SELECT * FROM rating_overrides")}
        titles: dict[str, dict] = {}
        episodes: dict[str, dict] = {}
        for v in self.conn.execute("SELECT * FROM videos ORDER BY path"):
            if v["kind"] == "episode" and v["show"]:
                sid = show_id(v["show"])
                t = titles.get(sid)
                if t is None:
                    t = titles[sid] = self._title(sid, "show", v["show"], v["year"], v["created"], meta.get(sid))
                    t["episodes"] = []
                em = epmeta.get(v["id"])
                ep = {
                    "id": v["id"], "show": sid, "season": v["season"], "number": v["episode"],
                    "title": (em["title"] if em and em["title"] else None) or v["title"] or f"Episode {v['episode']}",
                    "overview": em["overview"] if em else None,
                    "runtime": (em["runtime"] if em and em["runtime"] else None) or (int(v["duration"]) if v["duration"] else None),
                    "still": em["still"] if em else None,
                    "created": v["created"], "video": v,
                }
                t["episodes"].append(ep)
                t["created"] = max(t["created"], v["created"])
                episodes[v["id"]] = ep
            else:
                t = self._title(v["id"], "movie", v["title"] or v["path"], v["year"], v["created"], meta.get(v["id"]))
                t["video"] = v
                if not t["runtime"] and v["duration"]:
                    t["runtime"] = int(v["duration"])
                titles[v["id"]] = t
        for t in titles.values():
            if t["kind"] == "show":
                t["episodes"].sort(key=lambda e: (e["season"] or 0, e["number"] or 0))
                family = all(in_family_folder(e["video"]["path"]) for e in t["episodes"])
            else:
                family = in_family_folder(t["video"]["path"])
            t["rating_source"] = "tmdb" if t["rating"] else None
            if t["id"] in overrides:
                t["rating"], t["rating_source"] = overrides[t["id"]], "admin"
            elif family:
                t["rating"], t["rating_source"] = "family", "folder"
        if self.kids:
            titles = {k: t for k, t in titles.items() if t["rating"] == "family"}
            episodes = {k: e for k, e in episodes.items() if e["show"] in titles}
        self._titles, self._episodes = titles, episodes

    @staticmethod
    def _title(tid, kind, name, year, created, m) -> dict:
        ok = m is not None and m["status"] == "ok"
        return {
            "id": tid, "kind": kind,
            "title": (m["title"] if ok and m["title"] else None) or name,
            "year": (m["year"] if ok and m["year"] else None) or year,
            "created": created,
            "runtime": m["runtime"] if ok else None,
            "rating": m["rating"] if ok else None,
            "genres": _json(m["genres"], []) if ok else [],
            "overview": m["overview"] if ok else None,
            "directors": _json(m["directors"], []) if ok else [],
            "cast": _json(m["cast_list"], []) if ok else [],
            "poster": m["poster"] if ok else None,
            "backdrop": m["backdrop"] if ok else None,
            "logo": m["logo"] if ok else None,
            "colors": _json(m["colors"], None) if m is not None else None,
            "imdb_id": m["imdb_id"] if ok else None,
            "tmdb_id": m["tmdb_id"] if ok else None,
        }

    def titles(self) -> dict:
        self._load()
        return self._titles

    def title(self, tid: str) -> dict | None:
        return self.titles().get(tid)

    def episode(self, vid: str) -> dict | None:
        self._load()
        return self._episodes.get(vid)

    def video(self, vid: str):
        """The video row for a playable ID (movie or episode) this profile may see."""
        t = self.title(vid)
        if t and t["kind"] == "movie":
            return t["video"]
        ep = self.episode(vid)
        return ep["video"] if ep else None

    # ------------------------------------------------------------ per-profile state
    def progress_rows(self) -> dict:
        return {r["video_id"]: r for r in self.conn.execute(
            "SELECT * FROM progress WHERE profile_id = ?", (self.profile["id"],))}

    def my_list(self) -> list[str]:
        return [r["item_id"] for r in self.conn.execute(
            "SELECT item_id FROM my_list WHERE profile_id = ? ORDER BY added DESC", (self.profile["id"],))]

    # ------------------------------------------------------------ shapes
    @staticmethod
    def colors(t, with_tint=False) -> dict:
        from .tmdb import colors_for_title
        c = t["colors"] or colors_for_title(t["title"])
        return {k: c[k] for k in (("bg", "fg", "tint") if with_tint else ("bg", "fg"))}

    def poster_item(self, t) -> dict:
        item = {"id": t["id"], "kind": t["kind"], "title": t["title"], "year": t["year"],
                "art": {"poster": art_url(t["id"], "poster", 342, t["poster"])},
                "colors": self.colors(t)}
        if t["kind"] == "show":
            cutoff = _iso_days_ago(NEW_DAYS)
            new = sum(1 for e in t["episodes"] if e["created"] >= cutoff)
            if new and new < len(t["episodes"]):
                item["badge"] = f"{new} new episode{'s' if new != 1 else ''}"
        return item

    def _progress(self, vid, duration, rows) -> dict:
        r = rows.get(vid)
        seconds = r["seconds"] if r and not r["watched"] else 0
        dur = (r["duration"] if r and r["duration"] else None) or duration
        return {"seconds": int(seconds), "duration": int(dur) if dur else None}

    def next_up(self, show, rows) -> str | None:
        eps = show["episodes"]
        if not eps:
            return None
        started = [e for e in eps if e["id"] in rows and not rows[e["id"]]["watched"] and rows[e["id"]]["seconds"] > 0]
        if started:
            return max(started, key=lambda e: rows[e["id"]]["updated"])["id"]
        watched = [i for i, e in enumerate(eps) if e["id"] in rows and rows[e["id"]]["watched"]]
        if watched and watched[-1] + 1 < len(eps):
            return eps[watched[-1] + 1]["id"]
        return eps[0]["id"]

    def details(self, tid: str) -> dict | None:
        t = self.title(tid)
        if not t:
            return None
        rows = self.progress_rows()
        out = {
            "id": t["id"], "kind": t["kind"], "title": t["title"], "year": t["year"],
            "runtime": t["runtime"], "rating": t["rating"], "genres": t["genres"],
            "overview": t["overview"], "directors": t["directors"], "cast": t["cast"],
            "art": {"backdrop": art_url(t["id"], "backdrop", 1280, t["backdrop"]),
                    "logo": art_url(t["id"], "logo", 600, t["logo"]),
                    "poster": art_url(t["id"], "poster", 342, t["poster"])},
            "colors": self.colors(t, with_tint=True),
            "in_my_list": t["id"] in set(self.my_list()),
            "imdb_id": t["imdb_id"], "tmdb_id": t["tmdb_id"],
        }
        if self.profile["kind"] == "admin":
            # Where the rating came from: admin | folder | tmdb | null (unknown).
            out["rating_source"] = t["rating_source"]
        out["tech"] = tech_of(self._videos_of(t))
        if t["kind"] == "movie":
            r = rows.get(t["id"])
            out["watched"] = bool(r and r["watched"])
            out["progress"] = self._progress(t["id"], t["runtime"], rows)
        else:
            seasons: dict[int, list] = {}
            for e in t["episodes"]:
                r = rows.get(e["id"])
                seasons.setdefault(e["season"], []).append({
                    "id": e["id"], "number": e["number"], "title": e["title"], "overview": e["overview"],
                    "runtime": e["runtime"], "still": art_url(e["id"], "still", 640, e["still"]),
                    "progress": self._progress(e["id"], e["runtime"], rows),
                    "watched": bool(r and r["watched"]),
                })
            out["seasons"] = [{"number": n, "episodes": eps} for n, eps in sorted(seasons.items())]
            out["watched"] = all(rows.get(e["id"]) and rows[e["id"]]["watched"] for e in t["episodes"])
            out["progress"] = None
            out["next_up"] = self.next_up(t, rows)
        return out

    def continue_items(self) -> list[dict]:
        items = []
        for r in self.conn.execute(
                "SELECT * FROM progress WHERE profile_id = ? AND watched = 0 AND hidden = 0 AND seconds > 0 "
                "ORDER BY updated DESC", (self.profile["id"],)):
            vid = r["video_id"]
            t = self.title(vid)
            ep = self.episode(vid)
            if t and t["kind"] == "movie":
                duration = r["duration"] or t["runtime"]
                item = {"id": vid, "title_id": vid, "kind": "movie", "title": t["title"], "year": t["year"],
                        "art": {"still": art_url(vid, "backdrop", 640, t["backdrop"])}}
            elif ep:
                show = self.title(ep["show"])
                duration = r["duration"] or ep["runtime"]
                item = {"id": vid, "title_id": show["id"], "kind": "episode", "title": show["title"],
                        "year": show["year"],
                        "show": show["id"], "episode": f"S{ep['season']} E{ep['number']} · {ep['title']}",
                        "art": {"still": art_url(vid, "still", 640, ep["still"])
                                or art_url(show["id"], "backdrop", 640, show["backdrop"])}}
            else:
                continue
            if not duration:
                continue
            item["progress"] = {"seconds": int(r["seconds"]), "duration": int(duration),
                                "label": time_left(r["seconds"], duration)}
            items.append(item)
            if len(items) >= 20:
                break
        return items

    def home(self) -> dict:
        titles = list(self.titles().values())
        recent = sorted(titles, key=lambda t: t["created"], reverse=True)
        progress = self.progress_rows()
        featured = None
        pick = next((t for t in recent if t["backdrop"]), recent[0] if recent else None)
        if pick:
            rows = self.progress_rows()
            featured = {
                "id": pick["id"], "kind": pick["kind"], "title": pick["title"], "year": pick["year"],
                "runtime": pick["runtime"], "genres": pick["genres"], "rating": pick["rating"],
                "art": {"backdrop": art_url(pick["id"], "backdrop", 1280, pick["backdrop"]),
                        "logo": art_url(pick["id"], "logo", 600, pick["logo"])},
                "colors": self.colors(pick),
                "progress": None,
            }
            if pick["kind"] == "movie":
                p = self._progress(pick["id"], pick["runtime"], rows)
                featured["progress"] = p if p["seconds"] else None
        my = [self.title(i) for i in self.my_list()]
        rows = [
            {"key": "continue", "title": "Continue watching", "items": self.continue_items()},
            {"key": "my_list", "title": "My list", "items": [self.poster_item(t) for t in my if t]},
            {"key": "recent", "title": "Recently added", "items": [self.recent_item(t, progress) for t in recent[:20]]},
            {"key": "shows", "title": "Shows & collections",
             "items": [self.poster_item(t) for t in sorted(titles, key=lambda t: sort_name(t["title"]).lower())
                       if t["kind"] == "show"]},
        ]
        return {"featured": featured, "rows": [r for r in rows if r["items"]], "genres": self.genres()}

    def genres(self) -> list[str]:
        return sorted({g for t in self.titles().values() for g in t["genres"]})

    def _videos_of(self, t) -> list:
        return [e["video"] for e in t["episodes"]] if t["kind"] == "show" else [t["video"]]

    def _watched(self, t, rows) -> bool:
        ids = [e["id"] for e in t["episodes"]] if t["kind"] == "show" else [t["id"]]
        return bool(ids) and all(rows.get(i) and rows[i]["watched"] for i in ids)

    def _bucket(self, t) -> str | None:
        found = [resolution_bucket(picture_height(v)) for v in self._videos_of(t)]
        found = [b for b in found if b]
        return Counter(found).most_common(1)[0][0] if found else None

    def recent_item(self, t, rows) -> dict:
        item = self.poster_item(t)
        item["added_at"] = t["created"].replace(".000Z", "Z")
        item["watched"] = self._watched(t, rows)
        item["art"]["backdrop"] = art_url(t["id"], "backdrop", 640, t["backdrop"])
        return item

    def library(self, type_="all", genre=None, sort="added", offset=0, limit=60,
                unwatched=False, decade=None, resolution=None) -> dict:
        everything = list(self.titles().values())
        rows = self.progress_rows()
        items = everything
        if type_ in ("movie", "show"):
            items = [t for t in items if t["kind"] == type_]
        if genre:
            items = [t for t in items if genre.lower() in (g.lower() for g in t["genres"])]
        if unwatched:
            items = [t for t in items if not self._watched(t, rows)]
        if decade is not None:
            items = [t for t in items if t["year"] and t["year"] // 10 * 10 == decade]
        if resolution:
            items = [t for t in items if self._bucket(t) == resolution]
        if sort == "title":
            items.sort(key=lambda t: sort_name(t["title"]).lower())
        elif sort == "year":
            items.sort(key=lambda t: (t["year"] or 0, sort_name(t["title"]).lower()), reverse=True)
        else:
            items.sort(key=lambda t: t["created"], reverse=True)
        page = items[offset: offset + limit]
        # Choices worth offering across this profile's whole library (not narrowed
        # by the current filters), so the app never offers a filter that finds nothing.
        buckets = {self._bucket(t) for t in everything}
        facets = {
            "genres": self.genres(),
            "decades": sorted({t["year"] // 10 * 10 for t in everything if t["year"]}, reverse=True),
            "resolutions": [r for r in RESOLUTIONS if r in buckets],
            "unwatched": any(not self._watched(t, rows) for t in everything),
        }
        return {"total": len(items), "items": [self.poster_item(t) for t in page], "facets": facets}

    def queue(self, vid: str, size: int = 3) -> list[dict]:
        """The next few episodes after this one, for the player's Up next list."""
        ep = self.episode(vid)
        if not ep:
            return []
        eps = self.title(ep["show"])["episodes"]
        i = next(i for i, e in enumerate(eps) if e["id"] == vid)
        return [{"id": n["id"], "title": f"S{n['season']} E{n['number']} · {n['title']}", "runtime": n["runtime"],
                 "still": art_url(n["id"], "still", 320, n["still"])} for n in eps[i + 1: i + 1 + size]]

    def next_episode(self, vid: str) -> dict | None:
        ep = self.episode(vid)
        if not ep:
            return None
        eps = self.title(ep["show"])["episodes"]
        i = next(i for i, e in enumerate(eps) if e["id"] == vid)
        if i + 1 >= len(eps):
            return None
        n = eps[i + 1]
        return {"id": n["id"], "title": f"S{n['season']} E{n['number']} · {n['title']}"}

    def playable_ids(self, item_id: str) -> list[str]:
        """The video files behind a title: one for a movie, every episode for a show."""
        t = self.title(item_id)
        if t and t["kind"] == "show":
            return [e["id"] for e in t["episodes"]]
        return [item_id] if self.video(item_id) else []


def _iso_days_ago(days: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S.000Z", time.gmtime(time.time() - days * 86400))
