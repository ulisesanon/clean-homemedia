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
//
// Also: subtitles (tracks inside the file and subtitle files next to it,
// converted to WebVTT by the backend), audio language and picture quality
// (both need the converted HLS copy: browsers can't switch audio tracks of
// the original file), chapters, "Skip intro" (when a chapter is named like
// an intro), and "Next episode" with a countdown at the end of an episode.
// AirPlay: Safari shows its AirPlay button on this video (the TV must be
// able to reach this server's address, see docs/install-razer.md).

import type Hls from "hls.js";
import { AlertTriangle, Info, ListVideo, Loader2, SkipForward, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import {
  ApiError,
  directStreamUrl,
  getTracks,
  nextSaveSeq,
  startPlaybackSession,
  saveProgress,
  subtitleUrl,
  tmdbImage,
  type MediaItem,
  type MediaTracks,
  type Progress,
  type Quality,
} from "@/lib/api";
import { displayTitle, infoBarText, introChapter, languageName, preferredSubtitle } from "@/lib/library";
import { attachHls, autoQuality, canPlayDirect, type CaptionCue, captionAt, loadSubtitleCues, tooBigForHere } from "@/lib/playback";
import { useFullscreenCaptions } from "@/lib/useFullscreenCaptions";
import { usePanelFocus } from "@/lib/usePanelFocus";
import { cn, formatDuration } from "@/lib/utils";
import { InfoBar, useInfoBar } from "@/components/InfoBar";
import { DOCKED_FRAME, DockedBar } from "@/components/DockedBar";

type Mode = "direct" | "hls";

type Props = {
  item: MediaItem;
  /** Called after each successful save, so the library can update its progress bars. */
  onProgressSaved: (progress: Progress) => void;
  /** The episode after this one, if any (offered at the end with a countdown). */
  nextItem?: MediaItem | null;
  onPlayNext?: () => void;
  onClose?: () => void;
  /** Shrunk to the corner while another tab is open (the video keeps playing). */
  docked?: boolean;
  /** Back to the full player (from the corner). */
  onExpand?: () => void;
};

// Seconds of countdown before the next episode starts by itself.
const NEXT_EPISODE_COUNTDOWN = 10;
const QUALITY_LABELS: Record<Quality, string> = {
  original: "Original quality",
  "1080": "1080p",
  "720": "720p (slower connections)",
  "480": "480p (slow connections)",
};

// Choices made for one video (they reset when another video is picked).
// subtitle null = not picked yet: the preferred track once the track list is in.
type Choices = { mediaId: number; audio: number; subtitle: string | null };

// Save at most this often while playing.
const SAVE_EVERY_MS = 10_000;
// Don't bother resuming in the first few seconds, or right at the end.
const MIN_RESUME_SECONDS = 5;

// Where hls.js should start: the resume spot, or 0 for a spot in the first or
// last MIN_RESUME_SECONDS (those start from the beginning, as in
// handleLoadedMetadata).
function resumableSpot(target: number, duration: number | null): number {
  if (target < MIN_RESUME_SECONDS) return 0;
  if (duration && target >= duration - MIN_RESUME_SECONDS) return 0;
  return target;
}

// Plain-English meanings of the browser's video error codes.
const MEDIA_ERRORS: Record<number, string> = {
  1: "Playback was stopped.",
  2: "A network error interrupted the video.",
  3: "The browser couldn't decode this video.",
  4: "The browser can't play this file's format. Try HLS instead.",
};

const finiteOrNull = (n: number) => (Number.isFinite(n) && n > 0 ? n : null);

// How far into the video playback can go right now: its length, or, when the
// browser reports the length as infinite (Safari, while a video is still
// converting), the end of what it can seek to. null if it doesn't know.
function reachableEnd(video: HTMLVideoElement): number | null {
  const length = finiteOrNull(video.duration);
  if (length !== null) return length;
  const ranges = video.seekable;
  return ranges.length > 0 ? finiteOrNull(ranges.end(ranges.length - 1)) : null;
}

function pickAutomaticPlayback(item: MediaItem): { mediaId: number; mode: Mode; quality: Quality } {
  return {
    mediaId: item.id,
    mode: canPlayDirect(item) && !tooBigForHere(item) ? "direct" : "hls",
    quality: autoQuality(item),
  };
}

export function Player({ item, onProgressSaved, nextItem, onPlayNext, onClose, docked = false, onExpand }: Props) {
  const mediaId = item.id;
  const videoRef = useRef<HTMLVideoElement>(null);
  // The TV-style bar over the picture: on open and while paused.
  const infoVisible = useInfoBar(videoRef, mediaId);
  // Focus moves to the player when it opens (or is brought back from the
  // corner) and back to the Play button when it closes. No Escape-to-close
  // here: Escape is how you leave full screen, and the film must keep going.
  // Not moved again for the next episode, which can start while full screen.
  const panel = usePanelFocus<HTMLElement>({ enabled: !docked });
  // Snapshot the automatic choices for this video. A catalog refresh can
  // change the bitrate estimate, but only picking another video should reset it.
  const [automatic, setAutomatic] = useState(() => pickAutomaticPlayback(item));
  if (automatic.mediaId !== mediaId) setAutomatic(pickAutomaticPlayback(item));

  // Direct or HLS. Chosen automatically for each video (canPlayDirect) unless
  // you pick one yourself, or Direct turned out not to work (see fallBackToHls).
  const [modeChoice, setModeChoice] = useState<{ mediaId: number; mode: Mode; auto: boolean } | null>(null);
  const chosen = modeChoice?.mediaId === mediaId ? modeChoice : null;
  const mode: Mode = chosen?.mode ?? automatic.mode;
  const setMode = (next: Mode) => setModeChoice({ mediaId, mode: next, auto: false });
  const [modeNote, setModeNote] = useState<string | null>(null);
  // The quality you picked (kept for the next videos), or else one chosen per
  // video: smaller away from home when the file is big (autoQuality).
  const [qualityPick, setQuality] = useState<Quality | null>(null);
  const autoPicked = automatic.quality;
  const quality: Quality = qualityPick ?? autoPicked;
  const [choices, setChoices] = useState<Choices>({ mediaId, audio: 0, subtitle: null });
  const audio = choices.mediaId === mediaId ? choices.audio : 0;
  const [cues, setCues] = useState<CaptionCue[]>([]);
  const [caption, setCaption] = useState("");
  const [subtitleError, setSubtitleError] = useState<string | null>(null);
  const cuesRef = useRef<CaptionCue[]>([]);
  const [inIntro, setInIntro] = useState(false);
  const [countdown, setCountdown] = useState<number | null>(null);
  // This video's chapters and audio/subtitle tracks, fetched when it opens
  // (the library list leaves them out). Until they arrive, the menus are empty.
  const [trackLists, setTrackLists] = useState<MediaTracks | null>(null);
  const tracks = trackLists?.media_id === mediaId ? trackLists : null;
  const intro = introChapter(tracks?.chapters ?? []);
  const picked = choices.mediaId === mediaId ? choices.subtitle : null;
  // Until the track list arrives, no subtitles; then the preferred one.
  const subtitle = picked ?? (tracks ? preferredSubtitle(tracks.subtitle_tracks) : "off");
  const [status, setStatus] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [saveNote, setSaveNote] = useState<string | null>(null);

  // Where to resume. Set when a new video is picked, and kept up to date
  // after each save, so switching Direct <-> HLS continues from the latest spot.
  const resumeAt = useRef(0);
  // True once the current load has its metadata and, if needed, the resume
  // jump has finished. Saves only happen after that, so a just-started load
  // never saves "0:00" over your real position.
  const loaded = useRef(false);
  // True after asking the video to jump to a saved place, until that jump finishes.
  const resumePending = useRef(false);
  // HLS while the video is still being converted: the saved place may not be
  // converted yet. Then this holds that place until enough exists to jump to
  // it (see checkResume); meanwhile resumePending stays true, so nothing is
  // saved over it.
  const hlsConverting = useRef(false);
  const waitingToResume = useRef<number | null>(null);
  // While waiting: checked every second, and given up (stopWaiting) if the
  // converted part stops growing for 15 s (the conversion has ended).
  const waitTimer = useRef<ReturnType<typeof setInterval> | null>(null);
  const lastReachable = useRef({ end: 0, at: 0 });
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
    if (!video || !loaded.current || resumePending.current) return;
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
      if (!video || !loaded.current || resumePending.current) return;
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
    resumePending.current = false;
    hlsConverting.current = false;
    waitingToResume.current = null;
    if (waitTimer.current) clearInterval(waitTimer.current);
    waitTimer.current = null;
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

      // HLS (see lib/playback.ts): convert if needed, then play.
      const result = await attachHls(
        video,
        mediaId,
        audio,
        quality,
        {
          onStatus: setStatus,
          onBusy: setBusy,
          onError: setError,
          isCancelled: () => cancelled,
        },
        // Same bounds as handleLoadedMetadata: a spot in the first or last
        // few seconds starts from the beginning (hls.js plays from its
        // startPosition, not only fetches it; CodeRabbit review).
        resumableSpot(resumeAt.current, item.duration_seconds),
      );
      if (result && !cancelled) {
        hls = result.hls;
        hlsConverting.current = result.info.converting;
      } else result?.hls?.destroy();
    }

    load(video).catch((err: unknown) => {
      if (!cancelled) setError(err instanceof Error ? err.message : String(err));
    });

    // Clean up when switching video or mode, or leaving the page:
    // save where we are first, then empty the player.
    return () => {
      cancelled = true;
      if (loaded.current && !resumePending.current) {
        // Same video, other mode (Direct <-> HLS): remember the spot right
        // away. The save below finishes later, and the reloaded video can
        // be ready before it does; without this it resumed at the older
        // spot and jumped backward (found by a Greptile review). Not done
        // when switching to another video: that one has its own resume spot.
        if (currentId.current === mediaId) resumeAt.current = video.currentTime;
        void savePosition.current(mediaId, video.currentTime, finiteOrNull(video.duration), nextSaveSeq());
      }
      loaded.current = false;
      resumePending.current = false;
      waitingToResume.current = null;
      if (waitTimer.current) clearInterval(waitTimer.current);
      waitTimer.current = null;
      hls?.destroy();
      video.removeAttribute("src");
      video.load();
    };
    // item.duration_seconds is only read for the start position; a length
    // update from a rescan must not reload a video that's playing.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [mediaId, mode, audio, quality]);

  useEffect(() => {
    const controller = new AbortController();
    let retry: ReturnType<typeof setTimeout> | undefined;
    // A failed request is tried again while this video is open (5 s, then
    // 10, 20, 40, then every 60 s), so the menus fill in once the server is
    // back. Playback works meanwhile. Not for "not found"/"not allowed".
    const load = (wait: number) => {
      getTracks(mediaId, controller.signal).then(setTrackLists, (err: unknown) => {
        if (controller.signal.aborted) return;
        if (err instanceof ApiError && err.status >= 400 && err.status < 500 && err.status !== 408 && err.status !== 429) return;
        retry = setTimeout(() => load(Math.min(wait * 2, 60_000)), wait);
      });
    };
    load(5000);
    return () => {
      controller.abort();
      clearTimeout(retry);
    };
  }, [mediaId]);

  // Subtitles are drawn by the page. A caption track inside the video stays
  // invisible once the browser is playing the converted copy.
  useEffect(() => {
    cuesRef.current = cues;
  }, [cues]);
  useFullscreenCaptions(videoRef, cues);

  useEffect(() => {
    setSubtitleError(null);
    setCaption("");
    cuesRef.current = [];
    if (subtitle === "off") {
      setCues([]);
      return;
    }
    // Cleared first, so a failed load never leaves the previous language's
    // captions showing (also in the full-screen caption track).
    setCues([]);
    const controller = new AbortController();
    loadSubtitleCues(subtitleUrl(mediaId, subtitle), controller.signal)
      .then((next) => {
        if (!controller.signal.aborted) setCues(next);
      })
      .catch((err: unknown) => {
        if (!controller.signal.aborted) setSubtitleError(`Couldn't load subtitles: ${err instanceof Error ? err.message : err}`);
      });
    return () => controller.abort();
  }, [mediaId, subtitle]);

  // Next episode countdown: counts down once a second, then plays it.
  useEffect(() => {
    if (countdown === null) return;
    if (countdown <= 0) {
      setCountdown(null);
      onPlayNext?.();
      return;
    }
    const timer = setTimeout(() => setCountdown((c) => (c === null ? null : c - 1)), 1000);
    return () => clearTimeout(timer);
  }, [countdown, onPlayNext]);

  // A different video (e.g. the next episode started): no countdown or
  // playback-mode note left over.
  useEffect(() => {
    setCountdown(null);
    setModeNote(null);
  }, [mediaId]);

  const choose = (change: Partial<Omit<Choices, "mediaId">>) => setChoices({ mediaId, audio, subtitle, ...change });
  const pickAudio = (index: number) => {
    // Other audio tracks need the converted copy (browsers can't switch them).
    if (index !== 0) setMode("hls");
    choose({ audio: index });
  };

  // Video events --------------------------------------------------------

  // Direct was picked automatically but this browser can't play the file
  // after all: switch to the converted copy (HLS) by itself. Not done when you
  // chose Direct yourself; then the error is shown instead.
  const autoDirect = mode === "direct" && (!chosen || chosen.auto);
  const fallBackToHls = (why: string) => {
    setError(null);
    setModeNote(`${why} Switched to the converted version (HLS).`);
    setModeChoice({ mediaId, mode: "hls", auto: true });
  };

  // Start the video. A click already happened (a title, or Next episode), but
  // the file isn't ready until a moment later, so the browser is asked then.
  // If it refuses to start with sound, say so instead of sitting on a still frame.
  const startPlayback = () => {
    const video = videoRef.current;
    if (!video) return;
    video.muted = false;
    video.volume = 1;
    video.play().catch(() => {
      setStatus((current) => (current.includes("Press play") ? current : `${current} Press play ▶ to start.`));
    });
  };

  // Metadata is in: jump to the saved spot (once per load), then start.
  const handleLoadedMetadata = () => {
    const video = videoRef.current;
    if (!video || loaded.current || resumePending.current) return;
    // Only sound, no picture: the browser can't decode this video format
    // (Chrome does this with some HEVC files) even though it said it could.
    if (autoDirect && item.width && video.videoWidth === 0) {
      fallBackToHls("This browser plays only the sound of the original file.");
      return;
    }
    const target = resumeAt.current;
    const end = reachableEnd(video);
    // Jump now if the place is reachable, or if the length isn't known and
    // nothing is converting (the browser sorts it out, as before).
    if (target >= MIN_RESUME_SECONDS && (end !== null ? target < end - MIN_RESUME_SECONDS : !hlsConverting.current)) {
      resumePending.current = true;
      video.currentTime = target;
      setStatus((s) => `${s} Resumed at ${formatDuration(target)}.`);
      return;
    }
    // Your place isn't converted yet: wait for it (checkResume).
    // Not for a place in the file's last few seconds: that's treated like a
    // finished video (start from the beginning), as when nothing converts.
    const fullLength = item.duration_seconds;
    if (target >= MIN_RESUME_SECONDS && hlsConverting.current && (!fullLength || target < fullLength - MIN_RESUME_SECONDS)) {
      resumePending.current = true;
      waitingToResume.current = target;
      lastReachable.current = { end: end ?? 0, at: Date.now() };
      if (waitTimer.current) clearInterval(waitTimer.current);
      waitTimer.current = setInterval(checkResume, 1000);
      setStatus(`Getting to where you left off (${formatDuration(target)})… that part is still being converted.`);
      return;
    }
    loaded.current = true;
    startPlayback();
  };

  // Stop waiting for the saved place: play from here and save again as usual.
  // Without this, an unreachable place would leave the player waiting, and
  // saving nothing, for the rest of the session (found in code review).
  const stopWaiting = (message: string | null) => {
    if (waitTimer.current) clearInterval(waitTimer.current);
    waitTimer.current = null;
    if (waitingToResume.current === null) return;
    waitingToResume.current = null;
    if (message === null) return; // jumping to the place (see checkResume)
    resumePending.current = false;
    loaded.current = true;
    setStatus(message);
    startPlayback();
  };

  // While waiting: once the saved place is converted, jump there. Runs every
  // second and on "durationchange": Safari may report a growing video's
  // length as infinite and not announce growth (code review).
  const checkResume = () => {
    const video = videoRef.current;
    const target = waitingToResume.current;
    if (!video || target === null) return;
    const end = reachableEnd(video) ?? 0;
    if (target < end - MIN_RESUME_SECONDS) {
      stopWaiting(null);
      video.currentTime = target; // resumePending stays true until "seeked"
      setStatus(`Resumed at ${formatDuration(target)}. The rest is still being converted.`);
    } else if (end > lastReachable.current.end) {
      lastReachable.current = { end, at: Date.now() };
    } else if (Date.now() - lastReachable.current.at > 15_000) {
      stopWaiting("Couldn't get to where you left off; playing from the start.");
    }
  };

  const handleSeeked = () => {
    if (!resumePending.current) return;
    resumePending.current = false;
    loaded.current = true;
    startPlayback();
  };

  // While playing, save every 10 seconds (and notice when the intro is on).
  const handleTimeUpdate = () => {
    const video = videoRef.current;
    if (!video) return;
    if (!video.paused && Date.now() - lastSaveAt.current >= SAVE_EVERY_MS) saveNow();
    const line = captionAt(cuesRef.current, video.currentTime);
    setCaption((current) => (current === line ? current : line));
    const showSkip = Boolean(intro?.end && video.currentTime >= intro.start && video.currentTime < intro.end - 1);
    if (showSkip !== inIntro) setInIntro(showSkip);
  };

  const handleEnded = () => {
    saveNow();
    if (nextItem && onPlayNext) setCountdown(NEXT_EPISODE_COUNTDOWN);
  };

  const seekTo = (seconds: number) => {
    const video = videoRef.current;
    if (video) video.currentTime = seconds;
  };

  const subtitles = (tracks?.subtitle_tracks ?? []).filter((t) => t.supported);
  const info = infoBarText(item);
  const audioTracks = tracks?.audio_tracks ?? [];
  const chapters = tracks?.chapters ?? [];

  return (
    <section
      {...panel}
      id="player"
      className={cn(docked ? DOCKED_FRAME : "space-y-4", "outline-none")}
      aria-label={`Player: ${displayTitle(item)}`}
    >
      {docked ? (
        <DockedBar label="Now playing" title={`${item.media_type === "episode" && item.show_title ? `${item.metadata_title ?? item.show_title} · ` : ""}${displayTitle(item)}`} onExpand={onExpand} onClose={onClose} />
      ) : (
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="text-xs font-semibold tracking-widest text-white/60 uppercase">Now playing</p>
            <h2 className="text-3xl font-bold tracking-tight text-white">
              {item.media_type === "episode" && item.show_title ? `${item.metadata_title ?? item.show_title} · ` : ""}
              {displayTitle(item)}
            </h2>
          </div>
          {onClose && (
            <button
              type="button"
              onClick={onClose}
              className="flex items-center gap-2 rounded-full bg-surface px-4 py-2 text-sm text-white/80 ring-1 ring-white/10 hover:bg-surface-strong"
            >
              <X size={16} /> Close
            </button>
          )}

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
                  onChange={() => {
                  setModeNote(null);
                  setMode(m);
                }}
                  className="sr-only"
                />
                {m === "direct" ? "Direct stream" : "HLS (converted)"}
              </label>
            ))}
          </div>
        </div>
      )}

      <div className={cn("stage relative overflow-hidden bg-black", docked ? "rounded-xl" : "rounded-3xl shadow-2xl shadow-black/60 ring-1 ring-white/10")}>
        <video
          ref={videoRef}
          data-testid="player"
          controls
          playsInline
          className="aspect-video w-full bg-black"
          // Lets Safari offer AirPlay (send to an Apple TV).
          x-webkit-airplay="allow"
          onLoadedMetadata={handleLoadedMetadata}
          onSeeked={handleSeeked}
          onDurationChange={checkResume}
          onTimeUpdate={handleTimeUpdate}
          onPause={saveNow}
          onEnded={handleEnded}
          onError={(e) => {
            const code = e.currentTarget.error?.code;
            // Ignore errors from emptying the player during cleanup.
            if (code && e.currentTarget.getAttribute("src") !== null) {
              // 3 = couldn't decode, 4 = format not supported.
              if (autoDirect && (code === 3 || code === 4)) fallBackToHls("This browser can't play the original file.");
              else setError(MEDIA_ERRORS[code] ?? "The video couldn't be played.");
            }
          }}
        />
        {!docked && (
          <InfoBar
            visible={infoVisible}
            picture={tmdbImage(item.poster_path, "w185")}
            label="Now playing"
            title={info.title}
            details={info.details}
            description={item.overview}
          />
        )}
        {caption && !(infoVisible && !docked) && (
          <p
            data-testid="captions"
            className="pointer-events-none absolute inset-x-6 bottom-14 text-center text-lg leading-snug font-semibold whitespace-pre-line text-white"
            style={{ textShadow: "0 1px 2px #000, 0 0 8px #000" }}
          >
            {caption}
          </p>
        )}
        {!docked && inIntro && intro?.end != null && (
          <button
            type="button"
            onClick={() => {
              const at = intro.end ?? 0;
              seekTo(at);
              setInIntro(false);
            }}
            data-testid="skip-intro"
            className="pointer-events-auto absolute right-5 bottom-24 z-20 flex items-center gap-2 rounded-full bg-white px-5 py-2.5 text-sm font-semibold text-black shadow-xl hover:scale-105"
          >
            <SkipForward size={16} /> Skip intro
          </button>
        )}
        {!docked && nextItem && onPlayNext && countdown === null && !inIntro && (
          <button
            type="button"
            onClick={onPlayNext}
            data-testid="next-episode"
            className="pointer-events-auto absolute right-5 bottom-24 z-20 flex max-w-[min(100%-3rem,20rem)] items-center gap-2 rounded-full bg-black/70 px-5 py-2.5 text-sm font-semibold text-white shadow-xl ring-1 ring-white/25 backdrop-blur hover:bg-black/85"
          >
            <SkipForward size={16} aria-hidden />
            <span className="truncate">Next: {displayTitle(nextItem)}</span>
          </button>
        )}
        {!docked && countdown !== null && nextItem && (
          <div
            data-testid="next-episode-countdown"
            className="pointer-events-auto absolute inset-x-5 bottom-24 z-20 flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-black/80 p-4 ring-1 ring-white/20 backdrop-blur"
          >
            <span className="text-sm text-white/80">
              Next: <b className="text-white">{displayTitle(nextItem)}</b> in {countdown}s
            </span>
            <span className="flex gap-2">
              <button type="button" onClick={() => setCountdown(0)} className="rounded-full bg-white px-4 py-1.5 text-sm font-semibold text-black">
                Play now
              </button>
              <button type="button" onClick={() => setCountdown(null)} className="rounded-full bg-white/10 px-4 py-1.5 text-sm text-white">
                Cancel
              </button>
            </span>
          </div>
        )}
        {busy && (
          <div role="status" className="absolute inset-0 flex flex-col items-center justify-center gap-3 bg-black/70 text-white/80 backdrop-blur-sm">
            <Loader2 className="animate-spin" size={32} />
            <span className="text-sm">Preparing playback…</span>
          </div>
        )}
      </div>

      {!docked && (
        <>
          {/* Always present, so screen readers announce each new status (role="status" is polite). */}
          <div role="status" className="empty:sr-only">
            {status && !error && (
              <p data-testid="player-status" className="flex items-center gap-2 text-sm text-white/60">
                <Info size={14} aria-hidden /> {status}
              </p>
            )}
          </div>
          {error && (
            <p role="alert" data-testid="player-error" className="flex items-center gap-2 text-sm text-rose-300">
              <AlertTriangle size={16} /> {error}
            </p>
          )}
          {modeNote && (
            <p data-testid="mode-note" className="text-xs text-white/60">
              {modeNote}
            </p>
          )}
          {saveNote && <p className="text-xs text-amber-300">{saveNote}</p>}
          {subtitleError && <p className="text-xs text-amber-300">{subtitleError}</p>}

          {/* Subtitles, audio, quality, chapters */}
          <div className="flex flex-wrap items-center gap-3 text-sm">
            <label className="flex items-center gap-2 text-white/60">
              Subtitles
              <select
                data-testid="subtitle-select"
                value={subtitle}
                onChange={(e) => choose({ subtitle: e.target.value })}
                className="rounded-full bg-surface px-3 py-1.5 text-white ring-1 ring-white/10"
              >
                <option value="off">Off</option>
                {subtitles.map((t) => (
                  <option key={t.id} value={t.id}>
                    {languageName(t.language)}
                    {t.title && t.title !== t.language ? ` (${t.title})` : ""}
                    {t.kind === "external" ? " · file" : ""}
                  </option>
                ))}
              </select>
            </label>
            {audioTracks.length > 1 && (
              <label className="flex items-center gap-2 text-white/60">
                Audio
                <select
                  data-testid="audio-select"
                  value={audio}
                  onChange={(e) => pickAudio(Number(e.target.value))}
                  className="rounded-full bg-surface px-3 py-1.5 text-white ring-1 ring-white/10"
                >
                  {audioTracks.map((t) => (
                    <option key={t.index} value={t.index}>
                      {languageName(t.language)}
                      {t.title ? ` (${t.title})` : ""}
                      {t.channels && t.channels > 2 ? ` · ${t.channels}ch` : ""}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {mode === "hls" && (
              <label className="flex items-center gap-2 text-white/60">
                Quality
                <select
                  data-testid="quality-select"
                  value={quality}
                  onChange={(e) => setQuality(e.target.value as Quality)}
                  className="rounded-full bg-surface px-3 py-1.5 text-white ring-1 ring-white/10"
                >
                  {(Object.keys(QUALITY_LABELS) as Quality[]).map((q) => (
                    <option key={q} value={q}>
                      {QUALITY_LABELS[q]}
                    </option>
                  ))}
                </select>
                {qualityPick === null && autoPicked !== "original" && (
                  <span data-testid="quality-auto-note" className="text-xs text-white/60">
                    chosen for watching away from home
                  </span>
                )}
              </label>
            )}
          </div>
          {chapters.length > 1 && (
            <details className="rounded-2xl bg-surface p-3 text-sm ring-1 ring-white/10">
              <summary className="flex cursor-pointer items-center gap-2 text-white/70">
                <ListVideo size={14} /> Chapters ({chapters.length})
              </summary>
              <ol className="mt-2 grid gap-1 sm:grid-cols-2">
                {chapters.map((chapter, index) => (
                  <li key={`${chapter.start}-${index}`}>
                    <button
                      type="button"
                      onClick={() => seekTo(chapter.start)}
                      className="w-full rounded-lg px-2 py-1 text-left text-white/80 hover:bg-white/10"
                    >
                      <span className="mr-2 font-mono text-xs text-white/60">{formatDuration(chapter.start)}</span>
                      {chapter.title}
                    </button>
                  </li>
                ))}
              </ol>
            </details>
          )}
        </>
      )}
    </section>
  );
}
