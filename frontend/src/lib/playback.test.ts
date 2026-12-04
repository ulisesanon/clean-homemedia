import { afterEach, describe, expect, it, vi } from "vitest";
import { canPlayDirect } from "@/lib/playback";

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
