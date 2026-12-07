"use client";

// Captions are drawn by the page, on top of the video. When the video itself
// goes full screen (its own full-screen button, or an iPhone), only the video
// element is shown and those captions would vanish (CodeRabbit). So the same
// cues are also put in a caption track inside the video, shown only while the
// video element is the thing in full screen.

import { type RefObject, useEffect } from "react";
import type { CaptionCue } from "@/lib/playback";

type AppleVideo = HTMLVideoElement & { webkitDisplayingFullscreen?: boolean };

// A track can't be removed again, so one is reused per video element.
const tracks = new WeakMap<HTMLVideoElement, TextTrack>();

function showInFullscreen(video: HTMLVideoElement, cues: CaptionCue[]): () => void {
  if (typeof video.addTextTrack !== "function" || typeof VTTCue === "undefined") return () => undefined;
  const track = tracks.get(video) ?? video.addTextTrack("captions", "Captions", "und");
  tracks.set(video, track);
  track.mode = "hidden"; // cues can only be added while it isn't "disabled"
  for (const cue of [...(track.cues ?? [])]) track.removeCue(cue);
  for (const cue of cues) track.addCue(new VTTCue(cue.start, cue.end, cue.text));

  const update = () => {
    const videoFullscreen = document.fullscreenElement === video || (video as AppleVideo).webkitDisplayingFullscreen === true;
    track.mode = videoFullscreen ? "showing" : "hidden";
  };
  update();
  document.addEventListener("fullscreenchange", update);
  video.addEventListener("webkitbeginfullscreen", update);
  video.addEventListener("webkitendfullscreen", update);
  return () => {
    document.removeEventListener("fullscreenchange", update);
    video.removeEventListener("webkitbeginfullscreen", update);
    video.removeEventListener("webkitendfullscreen", update);
    for (const cue of [...(track.cues ?? [])]) track.removeCue(cue);
    track.mode = "disabled";
  };
}

export function useFullscreenCaptions(videoRef: RefObject<HTMLVideoElement | null>, cues: CaptionCue[]) {
  useEffect(() => {
    const video = videoRef.current;
    if (!video || cues.length === 0) return;
    return showInFullscreen(video, cues);
  }, [videoRef, cues]);
}
