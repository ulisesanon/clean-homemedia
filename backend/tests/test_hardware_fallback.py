"""When a graphics-card conversion fails (streamer._run_attempts).

Only a device or driver error switches every conversion to the processor,
and only for HARDWARE_RETRY_SECONDS; a file the card can't handle falls back
for that file alone. FFmpeg isn't run: its answers are faked.
"""

import subprocess
from pathlib import Path

import pytest

from app import streamer
from app.streamer import Profile

DEVICE_MISSING = "[AVHWDeviceContext] Cannot load libcuda.so.1\nDevice creation failed: -1."
BAD_FILE = "[h264 @ 0x55] Invalid NAL unit size\nError while decoding stream #0:0: Invalid data found"


@pytest.fixture
def nvenc(monkeypatch):
    """A backend set up for NVENC, with the clock under the test's control."""
    clock = {"now": 1000.0}
    monkeypatch.setattr(streamer, "TRANSCODE_HW_ACCEL", "nvenc")
    monkeypatch.setattr(streamer, "_hardware_failed_until", 0.0)
    monkeypatch.setattr(streamer.time, "monotonic", lambda: clock["now"])
    monkeypatch.setattr(streamer, "can_copy_video", lambda *_: False)
    monkeypatch.setattr(streamer, "can_copy_audio", lambda *_: False)
    monkeypatch.setattr(streamer, "_ffmpeg_command", lambda *_a, **options: options)
    return clock


def _fake_ffmpeg(monkeypatch, gpu_error: str) -> list[str]:
    """FFmpeg that fails on the graphics card with `gpu_error` and works on the processor."""
    used: list[str] = []

    def run(options):
        used.append(options["accel"])
        if options["accel"] == "none":
            return subprocess.CompletedProcess([], 0, "", "")
        return subprocess.CompletedProcess([], 1, "", gpu_error)

    monkeypatch.setattr(streamer, "_run_ffmpeg", run)
    return used


def test_device_error_uses_the_processor_for_a_while(nvenc, monkeypatch, tmp_path: Path):
    used = _fake_ffmpeg(monkeypatch, DEVICE_MISSING)
    assert streamer._run_attempts(tmp_path / "a.mkv", tmp_path, Profile()).returncode == 0
    assert used == ["nvenc", "none"]
    assert streamer.effective_hw_accel() == "none"

    # The next conversion doesn't try the card again...
    used.clear()
    streamer._run_attempts(tmp_path / "b.mkv", tmp_path, Profile())
    assert used == ["none"]

    # ...until the retry time has passed.
    nvenc["now"] += streamer.HARDWARE_RETRY_SECONDS + 1
    assert streamer.effective_hw_accel() == "nvenc"
    used.clear()
    streamer._run_attempts(tmp_path / "c.mkv", tmp_path, Profile())
    assert used == ["nvenc", "none"]


def test_one_bad_file_does_not_turn_the_card_off(nvenc, monkeypatch, tmp_path: Path):
    used = _fake_ffmpeg(monkeypatch, BAD_FILE)
    assert streamer._run_attempts(tmp_path / "bad.mkv", tmp_path, Profile()).returncode == 0
    assert used == ["nvenc", "none"]  # this file fell back to the processor
    assert streamer.effective_hw_accel() == "nvenc"  # everything else still uses the card


@pytest.mark.parametrize(
    "stderr",
    [
        "No NVENC capable devices found",
        "[h264_nvenc @ 0x1] No capable devices found",
        "Driver does not support the required nvenc API version. Required: 13.0 Found: 12.1",
        "[AVHWDeviceContext @ 0x1] No VA display found for device /dev/dri/renderD128.",
        "Failed to set value '/dev/dri/renderD128' for option 'vaapi_device': Invalid argument",
        "[AVHWDeviceContext @ 0x1] Failed to initialise VAAPI connection: -1 (unknown libva error).",
    ],
)
def test_device_errors_are_recognised(stderr):
    assert streamer._is_device_error(stderr)


@pytest.mark.parametrize(
    "stderr",
    [
        BAD_FILE,
        "Conversion failed!",
        "[h264_nvenc @ 0x1] 10 bit encode not supported",
        # The card is fine; this file is too big for it.
        "[h264_nvenc @ 0x1] Width 8192 exceeds 4096\n[h264_nvenc @ 0x1] No capable devices found",
        "[h264_nvenc @ 0x1] 10 bit encode not supported\n[h264_nvenc @ 0x1] No capable devices found",
    ],
)
def test_file_errors_are_not_device_errors(stderr):
    assert not streamer._is_device_error(stderr)
