"use client";

// The video player. It plays one catalog item in two possible ways:
//
//  - Direct: the browser plays the original file, fetching it piece by piece
//    (HTTP 206 range requests), so seeking works. Instant, but only for
//    formats the browser understands (usually MP4 with H.264 video).
//
//  - HLS: the backend first converts the video with FFmpeg into short
//    segments every browser can play, then the player fetches them in order.
//    Works for almost any file, but the first conversion takes a while.
//    Safari plays HLS by itself; Chrome and Firefox use the free hls.js library.
//
// Watch progress: when a video loads, it jumps to where you stopped last
// time (once per load). While you watch, your position is saved every 10
// seconds, and also when you pause, reach the end, switch videos, or the
// page is hidden or closed.

import type Hls from "hls.js";
import { AlertTriangle, Info, Loader2 } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  directStreamUrl,
  nextSaveSeq,
  startPlaybackSession,
  prepareHls,
  saveProgress,
  API_URL,
  type MediaItem,
  type Progress,
} from "@/lib/api";
import { cn, formatDuration } from "@/lib/utils";

type Mode = "direct" | "hls";

type Props = {
  item: MediaItem;
  /** Called after each successful save, so the library can update its progress bars. */
  onProgressSaved: (progress: Progress) => void;
};

// Save at most this often while playing.
const SAVE_EVERY_MS = 10_000;
// Don't bother resuming in the first few seconds, or right at the end.
const MIN_RESUME_SECONDS = 5;

// Plain-English meanings of the browser's video error codes.
const MEDIA_ERRORS: Record<number, string> = {
  1: "Playback was stopped.",
  2: "A network error interrupted the video.",
  3: "The browser couldn't decode this video.",
  4: "The browser can't play this file's format. Try HLS instead.",
};

const finiteOrNull = (n: number) => (Number.isFinite(n) && n > 0 ? n : null);

export function Player({ item, onProgressSaved }: Props) {
  const mediaId = item.id;
  const videoRef = useRef<HTMLVideoElement>(null);
  const [mode, setMode] = useState<Mode>("direct");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saveNote, setSaveNote] = useState<string | null>(null);

  // Where to resume. Set when a new video is picked, and kept up to date
  // after each save, so switching Direct <-> HLS continues from the latest spot.
  const resumeAt = useRef(0);
  // True once the current load has its metadata (and the resume jump is done).
  // Saves only happen after that, so a just-started load never saves "0:00"
  // over your real position.
  const loaded = useRef(false);
  // Overlapping-save guard: one save at a time. Saves requested meanwhile
  // are remembered, one per video (the newest wins for each), and sent
  // right after. One slot per video, so switching videos while a save is in
  // flight can't make one video's final position replace another's (found
  // by a Greptile review).
  const saving = useRef(false);
  const saveQueue = useRef(new Map<number, { position: number; duration: number | null; saveSeq: number }>());
  const lastSaveAt = useRef(0);
  // Ask the server for this page's playback session number right away, so
  // it's ready before the first save (used to order saves; see api.ts).
  useEffect(() => {
    void startPlaybackSession();
  }, []);
  const onSavedRef = useRef(onProgressSaved);
  onSavedRef.current = onProgressSaved;
  // The video currently picked. Read through a ref, so code that finishes
  // later (like a save that was sent for the previous video) compares
  // against what's selected *now*, not what was selected when it started.
  const currentId = useRef(mediaId);
  currentId.current = mediaId;

  // A new video was picked: work out where to resume. (Only when the video
  // changes, not every time its saved progress updates.)
  const resumeFor = useRef<number | null>(null);
  if (resumeFor.current !== mediaId) {
    resumeFor.current = mediaId;
    resumeAt.current = item.completed ? 0 : item.position_seconds;
  }

  // Save a position. Safe to call often: never runs two saves at once.
  // saveSeq is the save's number (nextSaveSeq), taken when the position was
  // read, so the server can tell newer saves from older ones that arrive late.
  const savePosition = useRef(
    async (_id: number, _position: number, _duration: number | null, _saveSeq: number) => {},
  );
  savePosition.current = async (id, position, duration, saveSeq) => {
    if (saving.current) {
      saveQueue.current.set(id, { position, duration, saveSeq });
      return;
    }
    saving.current = true;
    lastSaveAt.current = Date.now();
    try {
      const saved = await saveProgress(id, position, duration, saveSeq);
      // Only update the resume spot if this save is for the video that's
      // selected now. (A save sent for the previous video can finish after
      // you've picked another one; it must not move the new video's resume
      // spot. Found by a Greptile review.)
      if (id === currentId.current) resumeAt.current = saved.completed ? 0 : saved.position_seconds;
      onSavedRef.current(saved);
      setSaveNote(null);
    } catch (err) {
      setSaveNote(`Couldn't save your place: ${err instanceof Error ? err.message : String(err)}`);
    } finally {
      saving.current = false;
      // Send the next waiting save, if any (the rest follow one by one).
      const next = saveQueue.current.entries().next();
      if (!next.done) {
        const [nextId, entry] = next.value;
        saveQueue.current.delete(nextId);
        void savePosition.current(nextId, entry.position, entry.duration, entry.saveSeq);
      }
    }
  };

  const saveNow = () => {
    const video = videoRef.current;
    if (!video || !loaded.current) return;
    void savePosition.current(mediaId, video.currentTime, finiteOrNull(video.duration), nextSaveSeq());
  };

  // Save when the page is hidden (tab switched, phone locked, app switched)
  // or closed.
  //
  // Why (context for future changes): browsers often give a closing or
  // backgrounded page no other warning; on phones "visibilitychange" to
  // hidden is the last event a page reliably gets, and "pagehide" covers
  // reloads and closed tabs on desktop (Chrome's Page Lifecycle guide; MDN).
  // "unload"/"beforeunload" are unreliable and must not be used. The save is
  // sent straight away with keepalive (so it survives the page closing),
  // skipping the one-at-a-time queue, whose next turn might come too late.
  // Skipping the queue is safe: like every save, it carries its save number,
  // and the server ignores any older save that arrives after it (found by a
  // Greptile review).
  //
  // Note: "pagehide" must always save. When a tab closes, the browser fires
  // "pagehide" while the page still counts as "visible" (the switch to
  // hidden comes after), so checking for "hidden" there skipped the save.
  // That was measured: closing a tab at 6.5 s left the saved position at 0.
  useEffect(() => {
    const saveWithKeepalive = () => {
      const video = videoRef.current;
      if (!video || !loaded.current) return;
      saveProgress(mediaId, video.currentTime, finiteOrNull(video.duration), nextSaveSeq(), { keepalive: true }).catch(() => {
        // The page may be gone already; nothing more to do.
      });
    };
    const onVisibilityChange = () => {
      if (document.visibilityState === "hidden") saveWithKeepalive();
    };
    document.addEventListener("visibilitychange", onVisibilityChange);
    window.addEventListener("pagehide", saveWithKeepalive);
    return () => {
      document.removeEventListener("visibilitychange", onVisibilityChange);
      window.removeEventListener("pagehide", saveWithKeepalive);
    };
  }, [mediaId]);

  // Load (or reload) the player whenever the video or the mode changes.
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    let hls: Hls | null = null;
    let cancelled = false; // set when something else is picked meanwhile
    loaded.current = false;
    setError(null);

    async function load(video: HTMLVideoElement) {
      // Clear the "Converting…" overlay from any earlier HLS load. If you
      // switched to Direct while a conversion was still running, that load
      // was cancelled before it could clear it, and the overlay stayed on top
      // of the video (found by a Greptile review).
      setBusy(false);
      if (mode === "direct") {
        setStatus("Direct stream: playing the original file.");
        video.src = directStreamUrl(mediaId);
        return;
      }

      // HLS: ask the backend to prepare (convert) the video first.
      setBusy(true);
      setStatus("Preparing HLS… the first time, this converts the whole video and can take a while.");
      let info;
      try {
        // If the video is already being converted (by an earlier click or
        // another viewer), the backend answers 409 right away instead of
        // making this request wait, so ask again every few seconds until
        // it's ready. (The backend doesn't hold the request open: waiting
        // requests used to tie up the server; found by a Greptile review.)
        for (;;) {
          try {
            info = await prepareHls(mediaId);
            break;
          } catch (err) {
            if (!(err instanceof ApiError && err.status === 409) || cancelled) throw err;
            setStatus("Converting for HLS… (already in progress, checking again every few seconds)");
            await new Promise((resolve) => setTimeout(resolve, 3000));
            if (cancelled) return;
          }
        }
      } finally {
        if (!cancelled) setBusy(false);
      }
      if (cancelled) return;
      setStatus(`HLS ready: ${info.segment_count} segments${info.cached ? " (from the cache)" : " (just converted)"}.`);
      const playlist = `${API_URL}${info.playlist_url}`;

      // hls.js is loaded only when needed, so the page stays light.
      const { default: HlsLibrary } = await import("hls.js");
      if (cancelled) return;
      // hls.js first, native HLS second: the order hls.js recommends, because
      // some browsers (e.g. Chrome) say they can play HLS natively but fail
      // on some videos.
      if (HlsLibrary.isSupported()) {
        const player = new HlsLibrary();
        hls = player;
        let lastRecovery = 0;
        // Error handling as in the hls.js API docs (context for future
        // changes): non-fatal errors are retried by hls.js itself. For a
        // fatal *media* error (the browser's decoder choked), try one
        // recovery; if it happens again within 5 seconds, give up instead of
        // looping. A fatal *network* error means hls.js already used up its
        // retries; restarting at once could loop, so just report it.
        player.on(HlsLibrary.Events.ERROR, (_event, data) => {
          if (!data.fatal) return;
          if (data.type === HlsLibrary.ErrorTypes.MEDIA_ERROR && Date.now() - lastRecovery > 5000) {
            lastRecovery = Date.now();
            setStatus("Recovering from a playback problem…");
            player.recoverMediaError();
            return;
          }
          setError(`HLS playback failed: ${data.details}`);
          if (data.type !== HlsLibrary.ErrorTypes.NETWORK_ERROR) {
            player.destroy();
            hls = null; // already cleaned up; the cleanup below must not do it twice
          }
        });
        player.loadSource(playlist);
        player.attachMedia(video);
      } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
        video.src = playlist; // Safari plays HLS natively
      } else {
        throw new Error("This browser can't play HLS.");
      }
    }

    load(video).catch((err: unknown) => {
      if (!cancelled) setError(err instanceof Error ? err.message : String(err));
    });

    // Clean up when switching video or mode, or leaving the page:
    // save where we are first, then empty the player.
    return () => {
      cancelled = true;
      if (loaded.current) {
        // Same video, other mode (Direct <-> HLS): remember the spot right
        // away. The save below finishes later, and the reloaded video can
        // be ready before it does; without this it resumed at the older
        // spot and jumped backward (found by a Greptile review). Not done
        // when switching to another video: that one has its own resume spot.
        if (currentId.current === mediaId) resumeAt.current = video.currentTime;
        void savePosition.current(mediaId, video.currentTime, finiteOrNull(video.duration), nextSaveSeq());
      }
      loaded.current = false;
      hls?.destroy();
      video.removeAttribute("src");
      video.load();
    };
  }, [mediaId, mode]);

  // Video events --------------------------------------------------------

  // Metadata is in: jump to the saved spot (once per load).
  const handleLoadedMetadata = () => {
    const video = videoRef.current;
    if (!video || loaded.current) return;
    const target = resumeAt.current;
    const duration = finiteOrNull(video.duration);
    if (target >= MIN_RESUME_SECONDS && (!duration || target < duration - MIN_RESUME_SECONDS)) {
      video.currentTime = target;
      setStatus((s) => `${s} Resumed at ${formatDuration(target)}.`);
    }
    loaded.current = true;
  };

  // While playing, save every 10 seconds.
  const handleTimeUpdate = () => {
    const video = videoRef.current;
    if (video && !video.paused && Date.now() - lastSaveAt.current >= SAVE_EVERY_MS) saveNow();
  };

  return (
    <section id="player" className="space-y-4" aria-label="Player">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="text-xs font-semibold tracking-widest text-white/40 uppercase">Now playing</p>
          <h2 className="text-3xl font-bold tracking-tight text-white">{item.title}</h2>
        </div>

        {/* Direct / HLS toggle (a segmented control) */}
        <div role="radiogroup" aria-label="Playback mode" className="flex rounded-full bg-surface p-1 ring-1 ring-white/10">
          {(["direct", "hls"] as const).map((m) => (
            <label
              key={m}
              className={cn(
                "cursor-pointer rounded-full px-4 py-1.5 text-sm font-semibold transition-colors",
                mode === m ? "bg-white text-black" : "text-white/60 hover:text-white",
                "has-[:focus-visible]:ring-2 has-[:focus-visible]:ring-accent",
              )}
            >
              <input
                type="radio"
                name="playback-mode"
                value={m}
                checked={mode === m}
                onChange={() => setMode(m)}
                className="sr-only"
              />
              {m === "direct" ? "Direct stream" : "HLS (converted)"}
            </label>
          ))}
        </div>
      </div>

      <div className="relative overflow-hidden rounded-3xl bg-black shadow-2xl shadow-black/60 ring-1 ring-white/10">
        <video
          ref={videoRef}
          data-testid="player"
          controls
          playsInline
          className="aspect-video w-full bg-black"
          onLoadedMetadata={handleLoadedMetadata}
          onTimeUpdate={handleTimeUpdate}
          onPause={saveNow}
          onEnded={saveNow}
          onError={(e) => {
            const code = e.currentTarget.error?.code;
            // Ignore errors from emptying the player during cleanup.
            if (code && e.currentTarget.getAttribute("src") !== null) {
              setError(MEDIA_ERRORS[code] ?? "The video couldn't be played.");
            }
          }}
        />
        {busy && (
          <div className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-black/70 text-white/80 backdrop-blur-sm">
            <Loader2 className="animate-spin" size={32} />
            <span className="text-sm">Converting for HLS…</span>
          </div>
        )}
      </div>

      {status && !error && (
        <p data-testid="player-status" className="flex items-center gap-2 text-sm text-white/50">
          <Info size={14} /> {status}
        </p>
      )}
      {error && (
        <p role="alert" data-testid="player-error" className="flex items-center gap-2 text-sm text-rose-300">
          <AlertTriangle size={16} /> {error}
        </p>
      )}
      {saveNote && <p className="text-xs text-amber-300">{saveNote}</p>}
    </section>
  );
}
