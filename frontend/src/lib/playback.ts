// Starting HLS playback of a library video, shared by the player and Watch Party.
//
// Steps: ask the backend to prepare (convert) the video, waiting if it's
// already being converted (the backend answers 409 at once and we ask again
// every 3 seconds, so no request is held open), then play the playlist with
// hls.js (Chrome, Firefox, Edge) or natively (Safari). The sign-in cookie is
// sent with every playlist and segment request.

import type Hls from "hls.js";
import { ApiError, apiUrl, type HlsInfo, prepareHls, type Quality } from "@/lib/api";

// Codecs a browser can actually decode. DTS and Dolby (ac3) are what Blu-rays
// use; the picture still plays, but the sound stays silent. Those files are
// sent through the converted player instead.
const VIDEO_MIME: Record<string, string> = {
  h264: 'video/mp4; codecs="avc1.42E01E"',
  hevc: 'video/mp4; codecs="hvc1.1.6.L93.B0"',
  vp8: 'video/webm; codecs="vp8"',
  vp9: 'video/webm; codecs="vp9"',
  av1: 'video/mp4; codecs="av01.0.05M.08"',
};
const AUDIO_MIME: Record<string, string> = {
  aac: 'audio/mp4; codecs="mp4a.40.2"',
  mp3: "audio/mpeg",
  opus: 'audio/ogg; codecs="opus"',
  vorbis: 'audio/ogg; codecs="vorbis"',
  flac: "audio/flac",
  ac3: 'audio/mp4; codecs="ac-3"',
  eac3: 'audio/mp4; codecs="ec-3"',
};

export function browserCanPlayDirect(videoCodec: string | null, audioCodec: string | null): boolean {
  if (typeof document === "undefined") return false;
  const probe = document.createElement("video");
  const videoType = VIDEO_MIME[(videoCodec ?? "").toLowerCase()];
  if (!videoType || probe.canPlayType(videoType) === "") return false;
  if (!audioCodec) return true;
  const audioType = AUDIO_MIME[audioCodec.toLowerCase()];
  if (!audioType) return false;
  return probe.canPlayType(audioType) !== "";
}

type Callbacks = {
  onStatus: (text: string) => void;
  onBusy: (busy: boolean) => void;
  onError: (text: string) => void;
  isCancelled: () => boolean;
};

export async function attachHls(
  video: HTMLVideoElement,
  mediaId: number,
  audio: number,
  quality: Quality,
  { onStatus, onBusy, onError, isCancelled }: Callbacks,
): Promise<{ hls: Hls | null; info: HlsInfo } | null> {
  onBusy(true);
  onStatus("Preparing a copy this browser can play, with sound. The first time takes a little while.");
  let info: HlsInfo;
  try {
    for (;;) {
      try {
        info = await prepareHls(mediaId, audio, quality);
        break;
      } catch (err) {
        if (!(err instanceof ApiError && err.status === 409) || isCancelled()) throw err;
        onStatus("Converting for HLS… (already in progress, checking again every few seconds)");
        await new Promise((resolve) => setTimeout(resolve, 3000));
        if (isCancelled()) return null;
      }
    }
  } finally {
    if (!isCancelled()) onBusy(false);
  }
  if (isCancelled()) return null;
  onStatus(`HLS ready: ${info.segment_count} segments${info.cached ? " (from the cache)" : " (just converted)"}.`);
  const playlist = `${apiUrl()}${info.playlist_url}`;

  // hls.js is loaded only when needed, so the page stays light.
  const { default: HlsLibrary } = await import("hls.js");
  if (isCancelled()) return null;
  // hls.js first, native HLS second: the order hls.js recommends, because
  // some browsers (e.g. Chrome) say they can play HLS natively but fail on
  // some videos.
  if (HlsLibrary.isSupported()) {
    const player = new HlsLibrary({
      // Send the sign-in cookie with every playlist and segment request.
      xhrSetup: (xhr) => {
        xhr.withCredentials = true;
      },
    });
    let lastRecovery = 0;
    // Error handling as in the hls.js API docs: non-fatal errors are retried
    // by hls.js itself. For a fatal *media* error (the browser's decoder
    // choked), try one recovery; if it happens again within 5 seconds, give
    // up instead of looping. A fatal *network* error means hls.js already
    // used up its retries; restarting at once could loop, so just report it.
    player.on(HlsLibrary.Events.ERROR, (_event, data) => {
      if (!data.fatal) return;
      if (data.type === HlsLibrary.ErrorTypes.MEDIA_ERROR && Date.now() - lastRecovery > 5000) {
        lastRecovery = Date.now();
        onStatus("Recovering from a playback problem…");
        player.recoverMediaError();
        return;
      }
      onError(`HLS playback failed: ${data.details}`);
    });
    player.loadSource(playlist);
    player.attachMedia(video);
    return { hls: player, info };
  }
  if (video.canPlayType("application/vnd.apple.mpegurl")) {
    video.src = playlist; // Safari plays HLS natively (and sends cookies itself)
    return { hls: null, info };
  }
  throw new Error("This browser can't play HLS.");
}

export type CaptionCue = { start: number; end: number; text: string };

// "00:01:02.340" or "01:02.340" -> seconds. FFmpeg writes a comma sometimes.
function cueSeconds(stamp: string): number {
  const parts = stamp.trim().replace(",", ".").split(":");
  const seconds = Number(parts.pop());
  const minutes = parts.length ? Number(parts.pop()) : 0;
  const hours = parts.length ? Number(parts.pop()) : 0;
  return hours * 3600 + minutes * 60 + seconds;
}

// The converted video is not a normal file, so the browser's built-in caption
// track never appears on top of it. These cues are drawn by the page instead.
export function parseVtt(source: string): CaptionCue[] {
  const cues: CaptionCue[] = [];
  const lines = source.replace(/^\uFEFF/, "").split(/\r?\n/);
  const timing = /^((?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{1,3})\s+-->\s+((?:\d{1,2}:)?\d{2}:\d{2}[.,]\d{1,3})/;
  for (let i = 0; i < lines.length; i++) {
    const match = timing.exec(lines[i].trim());
    if (!match) continue;
    const text: string[] = [];
    while (++i < lines.length && lines[i].trim() !== "") {
      text.push(lines[i].trim().replace(/<[^>]+>/g, ""));
    }
    const start = cueSeconds(match[1]);
    const end = cueSeconds(match[2]);
    if (text.length && end > start) cues.push({ start, end, text: text.join("\n") });
  }
  return cues;
}

export function captionAt(cues: CaptionCue[], seconds: number): string {
  return cues
    .filter((cue) => seconds >= cue.start && seconds < cue.end)
    .map((cue) => cue.text)
    .join("\n");
}

export async function loadSubtitleCues(url: string, signal: AbortSignal): Promise<CaptionCue[]> {
  const res = await fetch(url, { credentials: "include", signal });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === "string" ? body.detail : `HTTP ${res.status}`);
  }
  return parseVtt(await res.text());
}

// Kept for callers that still want a blob address. The players draw cues themselves.
export async function subtitleBlobUrl(url: string, signal: AbortSignal): Promise<string> {
  const res = await fetch(url, { credentials: "include", signal });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === "string" ? body.detail : `HTTP ${res.status}`);
  }
  return URL.createObjectURL(await res.blob());
}
