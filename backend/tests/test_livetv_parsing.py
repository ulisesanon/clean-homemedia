"""Reading Live TV playlists and guides (livetv.py), without any network."""

from datetime import UTC, datetime

from app.livetv import _channel_keys, parse_m3u, parse_xmltv, parse_xmltv_time, redact

PLAYLIST = """#EXTM3U
#EXTINF:-1 tvg-id="news.uk" tvg-logo="http://x/logo.png" group-title="News, Sport",News One
http://host/live/user/pass/1.m3u8
#EXTINF:-1 tvg-id="news.uk" group-title="News, Sport",News One HD
http://host/live/user/pass/2.m3u8
#EXTGRP:ignored
#EXTINF:-1 tvg-chno="12",
http://host/3.ts
"""


def test_parse_m3u_reads_names_attributes_and_addresses():
    channels, warnings = parse_m3u(PLAYLIST)
    assert warnings == []
    assert [c.name for c in channels] == ["News One", "News One HD", "http://host/3.ts"]
    first = channels[0]
    assert first.tvg_id == "news.uk"
    assert first.group_title == "News, Sport"  # the comma inside quotes isn't the name separator
    assert first.logo_url == "http://x/logo.png"
    assert first.stream_url == "http://host/live/user/pass/1.m3u8"
    assert channels[2].channel_number == 12


def test_parse_m3u_warns_about_problems_but_keeps_going():
    channels, warnings = parse_m3u("http://host/orphan.ts\n")
    assert channels == []
    assert any("without a #EXTINF" in w for w in warnings)
    assert any("#EXTM3U" in w for w in warnings)


def test_channels_sharing_a_guide_id_keep_separate_stable_keys():
    channels, _ = parse_m3u(PLAYLIST)
    keys = _channel_keys(channels)
    assert len(set(keys)) == 3
    # Same playlist again (even with new stream tokens): same keys, same order.
    again, _ = parse_m3u(PLAYLIST.replace("/user/pass/", "/user/newtoken/"))
    assert _channel_keys(again) == keys


def test_identical_twins_get_distinct_keys():
    twins = '#EXTM3U\n#EXTINF:-1 tvg-id="a",Same\nhttp://h/1\n#EXTINF:-1 tvg-id="a",Same\nhttp://h/2\n'
    channels, _ = parse_m3u(twins)
    keys = _channel_keys(channels)
    assert len(keys) == 2 and keys[0] != keys[1]


def test_redact_hides_credentials_and_query():
    assert redact("http://user:secret@host:8080/get.php?username=u&password=p") == "http://host:8080/get.php?…"
    assert redact("https://host/path") == "https://host/path"
    assert redact("https://host/live/alice/s3cret/list.m3u") == "https://host/…/list.m3u"
    assert redact("http://host:99999/a/b") == "http://host/…/b"
    assert redact("/livetv/local.m3u") == "/livetv/local.m3u"
    assert redact("file:///livetv/local.m3u") == "file:///livetv/local.m3u"


def test_xmltv_times():
    assert parse_xmltv_time("20261203183000 +0100") == datetime(2026, 12, 3, 17, 30, tzinfo=UTC)
    assert parse_xmltv_time("20261203183000 -0230") == datetime(2026, 12, 3, 21, 0, tzinfo=UTC)
    assert parse_xmltv_time("20261203") == datetime(2026, 12, 3, tzinfo=UTC)
    assert parse_xmltv_time("20261203183000") == datetime(2026, 12, 3, 18, 30, tzinfo=UTC)
    assert parse_xmltv_time("not a time") is None
    assert parse_xmltv_time("20261399000000") is None  # month 13
    assert parse_xmltv_time(None) is None


GUIDE = b"""<?xml version="1.0" encoding="UTF-8"?>
<tv>
  <channel id="news.uk"><display-name>News One</display-name></channel>
  <programme start="20261203180000 +0000" stop="20261203190000 +0000" channel="news.uk">
    <title>Evening News</title><desc>Today's stories.</desc>
  </programme>
  <programme start="20261203190000 +0000" stop="20261203180000 +0000" channel="news.uk">
    <title>Ends before it starts</title>
  </programme>
</tv>
"""


def test_parse_xmltv_reads_programmes_and_display_names():
    guide = parse_xmltv(GUIDE)
    assert guide.display_names == {"news.uk": ["News One"]}
    assert [p.title for p in guide.programmes] == ["Evening News", "Ends before it starts"]
    programme = guide.programmes[0]
    assert programme.channel == "news.uk"
    assert programme.description == "Today's stories."
    assert programme.start == datetime(2026, 12, 3, 18, 0, tzinfo=UTC)
    # A programme whose end time is missing or wrong is assumed to last 30 minutes.
    backwards = guide.programmes[1]
    assert backwards.end == datetime(2026, 12, 3, 19, 30, tzinfo=UTC)
