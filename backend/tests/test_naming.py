"""Working out what a video is from its file name (naming.py)."""

import pytest

from app.naming import parse_path


@pytest.mark.parametrize(
    ("path", "title", "year"),
    [
        ("Movies/Big Buck Bunny (2008).mp4", "Big Buck Bunny", 2008),
        ("The.Matrix.1999.1080p.BluRay.x264.mkv", "The Matrix", 1999),
        ("Blade Runner 2049 (2017).mkv", "Blade Runner 2049", 2017),
        ("Some.Film.720p.WEB-DL.mkv", "Some Film", None),
        ("plain.mp4", "plain", None),
    ],
)
def test_movies(path, title, year):
    parsed = parse_path(path)
    assert parsed.media_type == "movie"
    assert parsed.title == title
    assert parsed.year == year
    assert parsed.show_title is None


@pytest.mark.parametrize(
    ("path", "show", "season", "episode", "label"),
    [
        ("Shows/Show Name/Season 1/Show Name - S01E02 - Pilot.mkv", "Show Name", 1, 2, "Show Name S01E02 - Pilot"),
        ("Show.Name.S01E02.720p.mkv", "Show Name", 1, 2, "Show Name S01E02"),
        ("Show Name/Season 02/03 - The Return.mkv", "Show Name", 2, 3, "Show Name S02E03 - The Return"),
        ("show name 1x05.avi", "show name", 1, 5, "show name S01E05"),
        ("Show Name/Season 1/S01E02E03.mkv", "Show Name", 1, 2, "Show Name S01E02"),
    ],
)
def test_episodes(path, show, season, episode, label):
    parsed = parse_path(path)
    assert parsed.media_type == "episode"
    assert parsed.show_title == show
    assert (parsed.season_number, parsed.episode_number) == (season, episode)
    assert parsed.title == label


def test_show_name_and_year_come_from_the_folder_when_the_file_has_none():
    parsed = parse_path("Show Name (2019)/Season 1/S01E01 - Pilot.mkv")
    assert parsed.show_title == "Show Name"
    assert parsed.year == 2019
    assert parsed.title == "Show Name S01E01 - Pilot"


def test_windows_paths_work_too():
    parsed = parse_path("Shows\\Show Name\\Season 1\\Show Name - S01E02.mkv")
    assert parsed.show_title == "Show Name"
    assert parsed.episode_number == 2


def test_a_numbered_file_outside_a_season_folder_is_a_movie():
    # "03 - Title.mkv" straight in the media folder: no show to attach it to.
    assert parse_path("03 - Title.mkv").media_type == "movie"
