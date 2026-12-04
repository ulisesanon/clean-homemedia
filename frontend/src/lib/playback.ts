// Starting HLS playback of a library video, shared by the player and Watch Party.
//
// Steps: ask the backend to prepare (convert) the video. It answers as soon
// as the first few seconds are ready and converts the rest while you watch
// (if it's still starting, it answers 409 and we ask again every 3 seconds).
// Then play the playlist with hls.js (Chrome, Firefox, Edge) or natively
// (Safari). The sign-in cookie is sent with every playlist and segment request.

import type Hls from "hls.js";
import { ApiError, apiUrl, type HlsInfo, type MediaItem, prepareHls, type Quality } from "@/lib/api";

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

export function canPlayDirect(item: Pick<MediaItem, "file_path" | "video_codec" | "audio_codec">): boolean {
  if (typeof document === "undefined") return true; // not in a browser (never used there)
  const extension = item.file_path.split(".").pop()?.toLowerCase() ?? "";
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
