// Starting HLS playback of a library video, shared by the player and Watch Party.
//
// Steps: ask the backend to prepare (convert) the video, waiting if it's
// already being converted (the backend answers 409 at once and we ask again
// every 3 seconds, so no request is held open), then play the playlist with
// hls.js (Chrome, Firefox, Edge) or natively (Safari). The sign-in cookie is
// sent with every playlist and segment request.

import type Hls from "hls.js";
import { ApiError, apiUrl, type HlsInfo, prepareHls, type Quality } from "@/lib/api";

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
  onStatus("Preparing HLS… the first time, this converts the whole video and can take a while.");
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
