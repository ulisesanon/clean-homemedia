"""Byte-range requests for direct streaming (streamer.parse_range).

The rules follow RFC 9110 §14.2; see parse_range's docstring for why some
requests are ignored (whole file, 200) rather than refused (416).
"""

import pytest

from app.streamer import ByteRange, RangeNotSatisfiable, parse_range

SIZE = 1000


def test_no_header_means_the_whole_file():
    assert parse_range(None, SIZE) is None


@pytest.mark.parametrize(
    ("header", "start", "end"),
    [
        ("bytes=500-999", 500, 999),
        ("bytes=500-", 500, 999),
        ("bytes=-500", 500, 999),
        ("bytes=0-0", 0, 0),
        ("bytes=0-5000", 0, 999),  # an end past the file is cut to the file
        ("bytes=-5000", 0, 999),  # more "last bytes" than the file has
        (" Bytes=10-19 ", 10, 19),  # case and spaces don't matter
    ],
)
def test_valid_ranges(header, start, end):
    byte_range = parse_range(header, SIZE)
    assert byte_range == ByteRange(start, end)
    assert byte_range.length == end - start + 1


@pytest.mark.parametrize("header", ["items=0-5", "bytes=0-99,200-299"])
def test_other_units_and_several_ranges_are_ignored(header):
    assert parse_range(header, SIZE) is None


def test_an_empty_file_ignores_the_range():
    assert parse_range("bytes=0-10", 0) is None


@pytest.mark.parametrize(
    "header",
    [
        "bytes=abc",
        "bytes=",
        "bytes=-",
        "bytes=-0",
        "bytes=1000-",  # starts past the end
        "bytes=600-500",  # backwards
        "bytes=" + "9" * 30 + "-",  # bigger than any file
        "bytes=" + "0" * 5000 + "1000-",  # thousands of digits must not crash
    ],
)
def test_bad_ranges_are_refused(header):
    with pytest.raises(RangeNotSatisfiable):
        parse_range(header, SIZE)
