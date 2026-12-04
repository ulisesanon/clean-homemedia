"""Working out what a video is from its file name and folders.

No internet needed: this reads the names people (and download apps like
Sonarr/Radarr) usually give files.

  Movies/Big Buck Bunny (2008).mp4             -> movie "Big Buck Bunny", 2008
  The.Matrix.1999.1080p.BluRay.x264.mkv        -> movie "The Matrix", 1999
  Shows/Show Name/Season 1/Show Name - S01E02 - Pilot.mkv
                                               -> episode of "Show Name", season 1, episode 2
  Show.Name.S01E02.720p.mkv                    -> episode of "Show Name", 1x2
  Show Name/Season 02/03 - The Return.mkv      -> episode of "Show Name", 2x3
  show name 1x05.avi                           -> episode of "show name", 1x5

Anything that doesn't look like an episode is treated as a movie.
"""

import re
from dataclasses import dataclass
from pathlib import PurePosixPath

# S01E02 (also s1e2, S01.E02, S01 E02); the first episode of S01E02E03 is used.
_SXXEXX = re.compile(r"(?i)(?<![a-z0-9])s(\d{1,3})[ ._-]?e(\d{1,4})")
# 1x02
_NXNN = re.compile(r"(?i)(?<![a-z0-9])(\d{1,2})x(\d{2,3})(?![a-z0-9])")
# A folder like "Season 1", "Season 02", "S01"
_SEASON_FOLDER = re.compile(r"(?i)^(?:season|series|staffel|saison|temporada)?[ ._-]*s?(\d{1,3})$")
# A file name that's only an episode number: "02", "02 - Title", "E02 Title", "Episode 2"
_EPISODE_ONLY = re.compile(r"(?i)^(?:e|ep|episode)?[ ._-]*(\d{1,4})(?:[ ._-]+(.*))?$")
# A year in brackets or on its own: (1999), [1999], .1999.
_YEAR = re.compile(r"(?<!\d)[(\[]?((?:19|20)\d{2})[)\]]?(?!\d)")
# Typical download-name extras; the title ends where these start.
_JUNK = re.compile(
    r"(?i)(?<![a-z0-9])(?:2160p|1080p|1080i|720p|576p|480p|4k|uhd|hdr10?|dv|bluray|blu-ray|brrip|bdrip|"
    r"web-?dl|webrip|web|hdtv|dvdrip|dvd|remux|x264|x265|h\.?264|h\.?265|hevc|avc|xvid|aac\d?|ac3|dts|"
    r"ddp?\d?(?:\.\d)?|atmos|10bit|proper|repack|extended|unrated|imax|multi|subbed|dubbed)(?![a-z0-9])"
)


@dataclass
class ParsedName:
    media_type: str  # "movie" or "episode"
    title: str  # what to show: the movie's name, or "Show S01E02 - Title"
    show_title: str | None = None
    season_number: int | None = None
    episode_number: int | None = None
    year: int | None = None


def _tidy(text: str) -> str:
    """Dots and underscores to spaces, brackets and stray dashes removed."""
    text = text.replace(".", " ").replace("_", " ")
    text = re.sub(r"[\[\](){}]", " ", text)
    text = " ".join(text.split())
    return text.strip(" -")


def _split_year(text: str) -> tuple[str, int | None]:
    """'The Matrix 1999 1080p' -> ('The Matrix', 1999). The last year wins
    (titles can contain years: "Blade Runner 2049 (2017)")."""
    matches = [m for m in _YEAR.finditer(text) if m.start() > 0]
    junk = _JUNK.search(text)
    cut = len(text)
    year = None
    if matches:
        last = matches[-1]
        year = int(last.group(1))
        cut = last.start()
    if junk and junk.start() > 0:
        cut = min(cut, junk.start())
    title = _tidy(text[:cut]) or _tidy(text)
    return title, year


def _episode_title(rest: str) -> str | None:
    """The part after S01E02, minus download extras: ' - Pilot.720p' -> 'Pilot'."""
    junk = _JUNK.search(rest)
    if junk:
        rest = rest[: junk.start()]
    rest = re.sub(r"(?i)^(?:e\d{1,4})+", "", rest.strip(" ._-"))  # S01E02E03: drop "E03"
    title = _tidy(rest)
    return title or None


def _show_from_folders(parts: list[str]) -> tuple[str | None, int | None]:
    """The show's name and season from folders like 'Show Name/Season 1/'."""
    folders = parts[:-1]
    season = None
    if folders and (match := _SEASON_FOLDER.match(folders[-1].strip())):
        season = int(match.group(1))
        folders = folders[:-1]
    show = _tidy(folders[-1]) if folders else None
    return show, season


def parse_path(relative_path: str) -> ParsedName:
    """Work out what a video is from its path inside the media folder."""
    parts = list(PurePosixPath(relative_path.replace("\\", "/")).parts)
    stem = PurePosixPath(parts[-1]).stem
    folder_show, folder_season = _show_from_folders(parts)

    match = _SXXEXX.search(stem) or _NXNN.search(stem)
    if match:
        season, episode = int(match.group(1)), int(match.group(2))
        before = stem[: match.start()]
        show, year = _split_year(before) if _tidy(before) else (None, None)
        show = show or folder_show
        if show:
            show, folder_year = _split_year(show)
            year = year or folder_year
        return _episode(show or "Unknown show", season, episode, _episode_title(stem[match.end() :]), year)

    # "Show/Season 2/03 - Title.mkv": the folders say it's a show.
    if folder_season is not None and folder_show and (only := _EPISODE_ONLY.match(stem.strip())):
        show, year = _split_year(folder_show)
        title = _episode_title(only.group(2) or "")
        return _episode(show, folder_season, int(only.group(1)), title, year)

    title, year = _split_year(stem)
    return ParsedName(media_type="movie", title=title or stem, year=year)


def _episode(show: str, season: int, episode: int, title: str | None, year: int | None) -> ParsedName:
    label = f"{show} S{season:02d}E{episode:02d}"
    return ParsedName(
        media_type="episode",
        title=f"{label} - {title}" if title else label,
        show_title=show,
        season_number=season,
        episode_number=episode,
        year=year,
    )
