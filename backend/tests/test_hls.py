"""Regression tests for the playlist served during and after an HLS conversion."""

import pytest

from app.main import _hls_response


@pytest.mark.parametrize(
    ("playlist_type", "snapshots", "expected"),
    [
        ("EVENT", [(2, [2, 2]), (4, [2, 2, 4])], 4),
        ("EVENT", [(8, [4, 8])], 8),  # Older cached stream copies
        ("VOD", [(8, [4, 8])], 8),
    ],
)
def test_served_hls_target_duration(tmp_path, playlist_type, snapshots, expected):
    playlist = tmp_path / "index.m3u8"
    for index, (target, durations) in enumerate(snapshots):
        text = f"#EXTM3U\n#EXT-X-PLAYLIST-TYPE:{playlist_type}\n#EXT-X-TARGETDURATION:{target}\n"
        text += "".join(f"#EXTINF:{duration},\nseg_{number:03}.ts\n" for number, duration in enumerate(durations))
        if index == len(snapshots) - 1:
            text += "#EXT-X-ENDLIST\n"
        playlist.write_text(text)
        response = _hls_response(playlist, playlist.name, immutable=True)
        assert response.body.decode() == text.replace(
            f"#EXT-X-TARGETDURATION:{target}\n", f"#EXT-X-TARGETDURATION:{expected}\n"
        ).replace("#EXTM3U\n", "#EXTM3U\n#EXT-X-START:TIME-OFFSET=0,PRECISE=YES\n")
