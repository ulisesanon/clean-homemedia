// Starting HLS playback of a library video, shared by the player and Watch Party.
//
// Steps: ask the backend to prepare (convert) the video. It answers as soon
// as the first few seconds are ready and converts the rest while you watch
// (if it's still starting, it answers 409 and we ask again every 3 seconds).
// Then play the playlist with hls.js (Chrome, Firefox, Edge) or natively
// (Safari). The sign-in cookie is sent with every playlist and segment request.

import type Hls from "hls.js";
import { ApiError, apiUrl, type HlsInfo, type MediaItem, prepareHls, type Quality } from "@/lib/api";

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
  startPosition = 0,
): Promise<{ hls: Hls | null; info: HlsInfo } | null> {
  onBusy(true);
  onStatus("Preparing HLS… playback starts as soon as the first seconds are ready.");
  let info: HlsInfo;
  try {
    for (;;) {
      try {
        info = await prepareHls(mediaId, audio, quality);
        break;
      } catch (err) {
        if (!(err instanceof ApiError && err.status === 409) || isCancelled()) throw err;
        onStatus("Starting the conversion… (checking again every few seconds)");
        await new Promise((resolve) => setTimeout(resolve, 3000));
        if (isCancelled()) return null;
      }
    }
  } finally {
    if (!isCancelled()) onBusy(false);
  }
  if (isCancelled()) return null;
  onStatus(
    info.converting
      ? "Converting while you watch: the rest is being prepared. Skipping ahead works up to the part that's ready."
      : `HLS ready: ${info.segment_count} segments${info.cached ? " (from the cache)" : " (just converted)"}.`,
  );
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
      // Fetch the resume spot first instead of the opening seconds (the
      // player then jumps there anyway). Only for a finished conversion: a
      // running one may not have reached that spot yet, and the player
      // already waits for it (handleDurationChange in Player.tsx).
      startPosition: startPosition > 0 && !info.converting ? startPosition : -1,
      // Keep up to 60 s ahead (hls.js default: 30 s), so Starlink's short
      // dropouts (satellite handovers) don't stall playback. hls.js always
      // fills maxBufferLength, even past maxBufferSize (that only stops it
      // going further, up to maxMaxBufferLength), so 60 s is the real target:
      // ~150 MB at the 20 Mbps ceiling, ~22 MB at 720p. At most 90 s already
      // watched is kept, so long films don't keep growing memory.
      maxBufferLength: 60,
      maxMaxBufferLength: 60,
      maxBufferSize: 120 * 1000 * 1000,
      backBufferLength: 90,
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

// Can this browser play the file as it is ("Direct stream")? Asked of the
// browser itself (canPlayType) from the file's container and codecs, which
// the library already knows. If not, the player uses HLS, which converts it
// (just a quick repackage when the picture is already H.264; see
// streamer.can_copy_video). If the browser says yes but then fails anyway,
// the player still switches to HLS by itself (see Player.tsx).
const VIDEO_CODECS: Record<string, string> = {
  h264: "avc1.640028",
  hevc: "hvc1.1.6.L120.90",
  vp8: "vp8",
  vp9: "vp09.00.10.08",
  av1: "av01.0.08M.08",
};
const AUDIO_CODECS: Record<string, string> = {
  aac: "mp4a.40.2",
  mp3: "mp4a.6B",
  opus: "opus",
  vorbis: "vorbis",
  flac: "flac",
  ac3: "ac-3",
  eac3: "ec-3",
};

export function canPlayDirect(item: Pick<MediaItem, "file_extension" | "video_codec" | "audio_codec">): boolean {
  if (typeof document === "undefined") return true; // not in a browser (never used there)
  // Missing only in an answer from an older backend (a tab left open across
  // an update): then use the converted copy rather than fail.
  const extension = item.file_extension?.toLowerCase() ?? "";
  // MKV, AVI, TS, WMV...: browsers don't reliably play these containers.
  const mime = extension === "webm" ? "video/webm" : ["mp4", "m4v", "mov"].includes(extension) ? "video/mp4" : null;
  if (!mime) return false;
  const video = item.video_codec ? VIDEO_CODECS[item.video_codec] : undefined;
  const audio = item.audio_codec ? AUDIO_CODECS[item.audio_codec] : undefined;
  if ((item.video_codec && !video) || (item.audio_codec && !audio)) return false; // a codec we don't know
  const codecs = [video, audio].filter(Boolean).join(", ");
  return document.createElement("video").canPlayType(codecs ? `${mime}; codecs="${codecs}"` : mime) !== "";
}

// Subtitles are fetched with the sign-in cookie and handed to the <track>
// element as a local "blob:" address, because a <track> from another port
// would need extra cross-site permissions to load.
export async function subtitleBlobUrl(url: string, signal: AbortSignal): Promise<string> {
  const res = await fetch(url, { credentials: "include", signal });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    throw new Error(typeof body?.detail === "string" ? body.detail : `HTTP ${res.status}`);
  }
  return URL.createObjectURL(await res.blob());
}

// Watching away from home (over Tailscale and Starlink), the upload from the
// server is often only 5 to 25 Mbps and changes by the minute, while a
// Blu-ray copy can need 30 to 80 Mbps. So away from home, a video whose
// average data rate is above REMOTE_MAX_BITS_PER_SECOND plays as a smaller
// HLS conversion by default (720p, capped at 3 Mbps). Choosing a quality or
// Direct stream by hand still works. "Away" is a guess from the address the
// page was opened with: localhost, home-network addresses (192.168.x.x,
// 10.x.x.x, 172.16-31.x.x), names ending in .local/.lan/.home.arpa and
// one-word names like "razer" count as home; everything else (a Tailscale
// 100.x address or *.ts.net name, a public domain) counts as away.
export const REMOTE_MAX_BITS_PER_SECOND = 6_000_000;

export function isAwayFromHome(hostname: string): boolean {
  const host = hostname.toLowerCase().replace(/^\[|\]$/g, "");
  if (!host || host === "localhost" || host.endsWith(".localhost") || host === "::1") return false;
  const ipv4 = host.match(/^(\d{1,3})\.(\d{1,3})\.\d{1,3}\.\d{1,3}$/);
  if (ipv4) {
    const [a, b] = [Number(ipv4[1]), Number(ipv4[2])];
    const home = a === 127 || a === 10 || (a === 192 && b === 168) || (a === 172 && b >= 16 && b <= 31) || (a === 169 && b === 254);
    return !home;
  }
  if (host.includes(":")) {
    // Tailscale's IPv6 addresses (fd7a:115c:a1e0::/48) sit inside the private
    // range, so check them first (CodeRabbit review).
    if (host.startsWith("fd7a:115c:a1e0:")) return true;
    return !/^(fe80:|fc|fd)/.test(host); // IPv6: link-local and private ranges are home
  }
  if ([".local", ".lan", ".home.arpa", ".internal"].some((ending) => host.endsWith(ending))) return false;
  return host.includes("."); // "razer" = home; "razer.tail1234.ts.net" or a domain = away
}

function pageHostname(): string {
  return typeof window === "undefined" ? "localhost" : window.location.hostname;
}

type SizeInfo = Pick<MediaItem, "file_size_bytes" | "duration_seconds" | "height">;

// True if this video is likely too big to play smoothly from here.
export function tooBigForHere(item: SizeInfo, hostname = pageHostname()): boolean {
  if (!isAwayFromHome(hostname)) return false;
  if (item.duration_seconds && item.duration_seconds > 0 && item.file_size_bytes > 0) {
    return (item.file_size_bytes * 8) / item.duration_seconds > REMOTE_MAX_BITS_PER_SECOND;
  }
  return (item.height ?? 0) > 720; // length unknown: go by picture size
}

// The HLS quality to start with when you haven't picked one yourself.
export function autoQuality(item: SizeInfo, hostname = pageHostname()): Quality {
  if (!tooBigForHere(item, hostname)) return "original";
  const height = item.height ?? 1080;
  return height > 720 ? "720" : height > 480 ? "480" : "original";
}
