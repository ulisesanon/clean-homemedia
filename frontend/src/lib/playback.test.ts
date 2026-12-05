import { afterEach, describe, expect, it, vi } from "vitest";
import { autoQuality, canPlayDirect, isAwayFromHome, resumePosition, tooBigForHere } from "@/lib/playback";

// canPlayDirect asks the browser (document.createElement("video").canPlayType).
// There's no browser here, so a stand-in answers "probably" for MP4 with
// H.264/AAC and WebM, and "" (no) for everything else.
function pretendBrowser(plays: (type: string) => boolean) {
  vi.stubGlobal("document", {
    createElement: () => ({ canPlayType: (type: string) => (plays(type) ? "probably" : "") }),
  });
}

afterEach(() => vi.unstubAllGlobals());

describe("canPlayDirect", () => {
  it("plays MP4 with H.264 and AAC directly", () => {
    const asked: string[] = [];
    pretendBrowser((type) => {
      asked.push(type);
      return type.startsWith("video/mp4");
    });
    expect(canPlayDirect({ file_path: "Film.MP4", video_codec: "h264", audio_codec: "aac" })).toBe(true);
    expect(asked).toEqual(['video/mp4; codecs="avc1.640028, mp4a.40.2"']);
  });
  it("never plays MKV or AVI directly, whatever the codecs", () => {
    pretendBrowser(() => true);
    expect(canPlayDirect({ file_path: "film.mkv", video_codec: "h264", audio_codec: "aac" })).toBe(false);
    expect(canPlayDirect({ file_path: "film.avi", video_codec: "h264", audio_codec: "mp3" })).toBe(false);
  });
  it("uses HLS for codecs it doesn't know, and asks the browser about the rest", () => {
    pretendBrowser((type) => !type.includes("hvc1"));
    expect(canPlayDirect({ file_path: "film.mp4", video_codec: "mpeg4", audio_codec: "aac" })).toBe(false);
    expect(canPlayDirect({ file_path: "film.mp4", video_codec: "hevc", audio_codec: "aac" })).toBe(false);
    expect(canPlayDirect({ file_path: "film.webm", video_codec: "vp9", audio_codec: "opus" })).toBe(true);
  });
  it("asks about the container alone when the codecs are unknown", () => {
    const asked: string[] = [];
    pretendBrowser((type) => {
      asked.push(type);
      return true;
    });
    expect(canPlayDirect({ file_path: "clip.mov", video_codec: null, audio_codec: null })).toBe(true);
    expect(asked).toEqual(["video/mp4"]);
  });
});

describe("isAwayFromHome", () => {
  it("treats this computer and home-network addresses as home", () => {
    for (const host of ["localhost", "127.0.0.1", "192.168.1.50", "10.0.0.7", "172.20.1.2", "razer", "nas.local", "[::1]", "fd12::5"]) {
      expect(isAwayFromHome(host), host).toBe(false);
    }
  });
  it("treats Tailscale and public names as away", () => {
    for (const host of ["100.101.102.103", "[FD7A:115C:A1E0::5]", "fd7a:115c:a1e0:abcd::1", "razer.tail1234.ts.net", "media.example.com", "172.32.0.1", "8.8.8.8"]) {
      expect(isAwayFromHome(host), host).toBe(true);
    }
  });
});

describe("autoQuality and tooBigForHere", () => {
  // A 2-hour film: 10 GB is ~11 Mbps, 3 GB is ~3.3 Mbps.
  const bigFilm = { file_size_bytes: 10e9, duration_seconds: 7200, height: 1080 };
  const smallFilm = { file_size_bytes: 3e9, duration_seconds: 7200, height: 1080 };
  it("keeps the original at home, however big", () => {
    expect(autoQuality(bigFilm, "192.168.1.50")).toBe("original");
    expect(tooBigForHere(bigFilm, "localhost")).toBe(false);
  });
  it("picks 720p away from home only when the file's data rate is too high", () => {
    expect(autoQuality(bigFilm, "razer.tail1234.ts.net")).toBe("720");
    expect(autoQuality(smallFilm, "razer.tail1234.ts.net")).toBe("original");
    expect(autoQuality({ ...bigFilm, height: 720 }, "100.64.0.1")).toBe("480");
  });
  it("goes by picture size when the length is unknown", () => {
    expect(tooBigForHere({ file_size_bytes: 5e9, duration_seconds: null, height: 2160 }, "100.64.0.1")).toBe(true);
    expect(tooBigForHere({ file_size_bytes: 5e9, duration_seconds: null, height: 720 }, "100.64.0.1")).toBe(false);
  });
});

describe("resumePosition", () => {
  it.each([
    [4.99, 100, 0],
    [5, 100, 5],
    [94.99, 100, 94.99],
    [95, 100, 0],
    [99, 100, 0],
    [15, null, 15],
  ])("normalizes %s seconds with duration %s to %s", (position, duration, expected) => {
    expect(resumePosition(position, duration)).toBe(expected);
  });
});
