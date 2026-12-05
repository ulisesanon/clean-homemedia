"""The playlist as served to players (main._hls_response)."""

from app import main

GROWING = "#EXTM3U\n#EXT-X-VERSION:3\n#EXT-X-TARGETDURATION:2\n#EXT-X-PLAYLIST-TYPE:EVENT\n#EXTINF:2.0,\nseg_000.ts\n"


def test_playlist_starts_at_the_beginning_and_keeps_one_target_duration(tmp_path):
    playlist = tmp_path / "index.m3u8"
    playlist.write_text(GROWING)
    text = main._hls_response(playlist, "index.m3u8", immutable=True).body.decode()
    assert "#EXT-X-START:TIME-OFFSET=0,PRECISE=YES" in text
    # The first 2 s segments must not make it say 2 now and 4 later.
    assert "#EXT-X-TARGETDURATION:4\n" in text
    # A longer target (copied picture, split at its own keyframes) is kept.
    playlist.write_text(GROWING.replace("TARGETDURATION:2", "TARGETDURATION:10"))
    assert "#EXT-X-TARGETDURATION:10\n" in main._hls_response(playlist, "index.m3u8", immutable=True).body.decode()
