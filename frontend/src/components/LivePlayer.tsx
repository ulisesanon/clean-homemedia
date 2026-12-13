"use client";

// Plays one Live TV channel. The video always comes through the backend
// (/api/livetv/stream/{id}), never straight from the channel's address.
//
// Two kinds of channel:
//   - HLS (address ends in .m3u8): played with hls.js, like the library's
//     HLS mode (Safari plays it by itself).
//   - A continuous stream (often MPEG-TS, ".ts"): handed to the browser's
//     own player. Many browsers can't decode MPEG-TS; then the page says so.
//
// If playing fails, the page asks the backend what went wrong ("didn't
// answer in time", ...) and shows that. The backend remembers the last
// failure, so asking doesn't connect to the channel a second time (many
// providers allow only one connection per account).
//
// A "Next channel" overlay (like Next episode) lets you skip ahead. Auto-skip
// only runs after a real playback failure (also one after the channel had
// started), or when a channel sends no signal at all for 45 s — not while a
// channel is still tuning in (slow IPTV feeds often take longer).

import type Hls from "hls.js";
import { AlertTriangle, Info, Radio, SkipForward, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { DOCKED_FRAME, DockedBar } from "@/components/DockedBar";
import { InfoBar, useInfoBar } from "@/components/InfoBar";
import { apiUrl, type LiveChannel, liveStreamProblem, liveStreamUrl } from "@/lib/api";
import { cn } from "@/lib/utils";

type Props = {
  channel: LiveChannel;
  /** The next channel in the guide (for the skip overlay). */
  nextChannel?: LiveChannel | null;
  /** Skip to the next channel (manual button, or after an error countdown). */
  onSkipChannel?: (reason: "manual" | "error") => void;
  onClose: () => void;
  /** Shrunk to the corner while another tab is open (the channel keeps playing). */
  docked?: boolean;
  /** Back to the full player (from the corner). */
  onExpand?: () => void;
  /** Changes on every channel pick, so picking the playing one scrolls to it too. */
  scrollRequest?: number;
};

// "6:00 – 7:30 PM" in the viewer's own time.
const clock = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

// Seconds before auto-skipping after a hard playback failure.
const ERROR_SKIP_COUNTDOWN = 5;
// Only for channels that never get a playlist/frame at all (not slow starters).
const NO_SIGNAL_TIMEOUT_MS = 45_000;

export function LivePlayer({
  channel,
  nextChannel = null,
  onSkipChannel,
  onClose,
  docked = false,
  onExpand,
  scrollRequest = 0,
}: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  // The TV-style bar: when a channel is tuned, and while paused.
  const infoVisible = useInfoBar(videoRef, channel.id);
  const onSkipRef = useRef(onSkipChannel);
  const nextRef = useRef(nextChannel);
  const dockedRef = useRef(docked);
  onSkipRef.current = onSkipChannel;
  nextRef.current = nextChannel;
  dockedRef.current = docked;
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [skipCountdown, setSkipCountdown] = useState<number | null>(null);
  const channelId = channel.id;
  const isHls = channel.is_hls;
  const canSkip = Boolean(nextChannel && onSkipChannel);

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    let hls: Hls | null = null;
    let cancelled = false; // set when another channel is picked meanwhile
    // Three separate facts (CodeRabbit: one flag for all of them broke slow
    // channels, Safari, and errors after the channel had started):
    let hasSignal = false; // a playlist or the video's details arrived: it's tuning, not dead
    let hasPlayed = false; // real frames played
    let failed = false; // this attempt has already failed (the no-signal timer is retired)
    let usingHls = false; // native <video> errors are ignored; hls.js owns recovery
    let noSignalTimer = 0;
    setError(null);
    setSkipCountdown(null);
    setStatus("Tuning in…");
    const url = liveStreamUrl(channelId);

    function stopPlayer() {
      hls?.destroy();
      hls = null;
      if (!video) return;
      video.removeAttribute("src");
      video.load();
    }

    // A real failure: before or after the channel started (hls.js has already
    // used its own retries by then), so stop, say why, and offer the next channel.
    function fail(message: string) {
      if (cancelled || failed) return;
      failed = true;
      window.clearTimeout(noSignalTimer); // it must not start a second countdown after "Stay"
      stopPlayer();
      setError(message);
      setStatus(null);
      // Don't auto-skip while docked — the Stay/Skip UI is hidden then.
      if (nextRef.current && onSkipRef.current && !dockedRef.current) setSkipCountdown(ERROR_SKIP_COUNTDOWN);
    }

    // Playback failed: show the backend's reason if it has one, else `fallback`.
    // A "never started" timeout is dropped if a signal arrived while asking;
    // a real playback error is still reported.
    async function explain(fallback: string, fromTimeout = false) {
      const problem = await liveStreamProblem(channelId);
      if (cancelled || (fromTimeout && hasSignal)) return;
      fail(problem ?? fallback);
    }

    function markSignal() {
      hasSignal = true;
    }

    function markLive(note = "Live") {
      if (cancelled || failed) return;
      hasSignal = true;
      hasPlayed = true;
      setStatus(note);
      setError(null);
      setSkipCountdown(null);
    }

    async function load(video: HTMLVideoElement) {
      if (!isHls) {
        video.src = url;
        return;
      }
      // hls.js is loaded only when needed, so the page stays light.
      const { default: HlsLibrary } = await import("hls.js");
      if (cancelled) return;
      if (HlsLibrary.isSupported()) {
        usingHls = true;
        const backend = apiUrl();
        const player = new HlsLibrary({
          liveDurationInfinity: true,
          // Live IPTV drops segments often; keep a bigger cushion so short
          // stalls don't look like the channel died.
          maxBufferLength: 30,
          maxMaxBufferLength: 60,
          liveSyncDurationCount: 3,
          // The playlist and its pieces come from this server (the backend
          // relays them, so provider addresses and logins never reach the
          // page), which needs the sign-in cookie. Anything else gets none.
          xhrSetup: (xhr, address) => {
            if (address.startsWith(backend)) xhr.withCredentials = true;
          },
        });
        hls = player;
        let lastMediaRecovery = 0;
        let recoveryQueued = false;
        let networkRetries = 0;
        let mediaRetries = 0;
        player.on(HlsLibrary.Events.MANIFEST_PARSED, () => {
          markSignal();
          if (!cancelled && !hasPlayed) setStatus("Tuning in…");
        });
        player.on(HlsLibrary.Events.FRAG_BUFFERED, () => {
          if (!cancelled) networkRetries = 0;
        });
        player.on(HlsLibrary.Events.ERROR, (_event, data) => {
          if (!data.fatal || cancelled) return; // hls.js retries small problems by itself
          // Live feeds hiccup constantly. Recover instead of tearing the
          // player down (that was stopping channels right after they started).
          if (data.type === HlsLibrary.ErrorTypes.NETWORK_ERROR && networkRetries < 8) {
            networkRetries += 1;
            setStatus("Reconnecting…");
            window.setTimeout(() => {
              if (!cancelled && hls === player) player.startLoad();
            }, 400 * networkRetries);
            return;
          }
          // A recovery already waiting covers this error too, even the last one.
          if (data.type === HlsLibrary.ErrorTypes.MEDIA_ERROR && recoveryQueued) return;
          if (data.type === HlsLibrary.ErrorTypes.MEDIA_ERROR && mediaRetries < 5) {
            // At most one recovery per 3 s: an error inside that time waits
            // for it instead of ending playback with retries left (CodeRabbit).
            mediaRetries += 1;
            recoveryQueued = true;
            setStatus("Recovering…");
            const wait = Math.max(0, lastMediaRecovery + 3000 - Date.now());
            window.setTimeout(() => {
              recoveryQueued = false;
              if (cancelled || hls !== player) return;
              lastMediaRecovery = Date.now();
              player.recoverMediaError();
            }, wait);
            return;
          }
          player.destroy();
          hls = null; // already cleaned up; the cleanup below must not do it twice
          void explain(`This channel stopped playing (${data.details}). It may have gone offline; try again.`);
        });
        player.loadSource(url);
        player.attachMedia(video);
      } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
        video.src = url; // Safari plays HLS natively
      } else {
        fail("This browser can't play HLS channels.");
      }
    }

    load(video).catch((err: unknown) => {
      if (!cancelled) fail(err instanceof Error ? err.message : String(err));
    });

    // The browser's own player failed (continuous streams, or Safari HLS).
    // While hls.js owns the element, ignore native errors — recovery runs there
    // (and after destroy, usingHls stays true so we don't mis-report MPEG-TS).
    const handleError = () => {
      if (cancelled || usingHls || video.getAttribute("src") === null) return;
      void explain(
        "This channel's video format can't be played in this browser (common for MPEG-TS streams). " +
          "Try a channel with an .m3u8 (HLS) address, or open it in VLC.",
      );
    };
    const handlePlaying = () => markLive("Live");
    // Start playing as soon as there's enough video. Browsers may block
    // starting with sound until you've clicked play; then say so instead of
    // showing "Tuning in…" for ever.
    const handleCanPlay = () => {
      markSignal();
      if (failed) return;
      setSkipCountdown(null);
      if (!video.paused) return;
      video.play().catch((reason: unknown) => {
        // Only the browser's autoplay block means "press play". An AbortError
        // is the player being emptied after a failure: keep that failure's
        // countdown (CodeRabbit).
        const blocked = reason instanceof DOMException && reason.name === "NotAllowedError";
        if (cancelled || failed || !blocked) return;
        hasPlayed = true;
        setError(null);
        setSkipCountdown(null);
        setStatus("Ready: press play ▶ to start (your browser didn't allow it to start by itself).");
      });
    };
    video.addEventListener("error", handleError);
    video.addEventListener("playing", handlePlaying);
    video.addEventListener("canplay", handleCanPlay);
    // Safari's own HLS player: the video's details arriving is a signal too.
    video.addEventListener("loadedmetadata", markSignal);

    // Only for channels that get no signal at all: a slow channel whose
    // playlist arrived keeps tuning however long it takes.
    noSignalTimer = window.setTimeout(() => {
      if (!cancelled && !hasSignal && !failed) {
        void explain("This channel never started. Trying the next one…", true);
      }
    }, NO_SIGNAL_TIMEOUT_MS);

    // Switching channel or closing: stop the video. The browser then closes
    // its connection, and the backend closes the one to the channel.
    return () => {
      cancelled = true;
      window.clearTimeout(noSignalTimer);
      video.removeEventListener("error", handleError);
      video.removeEventListener("playing", handlePlaying);
      video.removeEventListener("canplay", handleCanPlay);
      video.removeEventListener("loadedmetadata", markSignal);
      hls?.destroy();
      video.removeAttribute("src");
      video.load();
    };
  }, [channelId, isHls]);

  // Error auto-skip countdown (same idea as Next episode).
  useEffect(() => {
    if (skipCountdown === null) return;
    if (skipCountdown <= 0) {
      setSkipCountdown(null);
      onSkipRef.current?.("error");
      return;
    }
    const timer = window.setTimeout(() => setSkipCountdown((c) => (c === null ? null : c - 1)), 1000);
    return () => window.clearTimeout(timer);
  }, [skipCountdown]);

  // Bring the whole player on screen when tuning a channel (clears the fixed nav).
  useEffect(() => {
    if (docked) return;
    const node = document.getElementById("live-player");
    if (!node) return;
    const frame = window.requestAnimationFrame(() => {
      node.scrollIntoView({ behavior: "smooth", block: "start", inline: "nearest" });
    });
    return () => window.cancelAnimationFrame(frame);
  }, [channelId, docked, scrollRequest]);

  return (
    <section
      id="live-player"
      className={docked ? DOCKED_FRAME : "scroll-mt-28 space-y-4"}
      aria-label="Live TV player"
    >
      {docked ? (
        <DockedBar label="Live TV" title={channel.name} onExpand={onExpand} onClose={onClose} />
      ) : (
        <div className="flex flex-wrap items-end justify-between gap-4">
          <div>
            <p className="flex items-center gap-2 text-xs font-semibold tracking-widest text-rose-300 uppercase">
              <Radio size={14} /> Live TV
            </p>
            <h2 className="text-3xl font-bold tracking-tight text-white">
              {channel.channel_number != null && <span className="mr-2 text-white/60">{channel.channel_number}</span>}
              {channel.name}
            </h2>
            {channel.now && <p className="text-sm text-white/60">Now: {channel.now.title}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            className="flex items-center gap-2 rounded-full bg-surface px-4 py-2 text-sm text-white/80 ring-1 ring-white/10 transition hover:bg-surface-strong focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none"
          >
            <X size={16} /> Stop watching
          </button>
        </div>
      )}

      <div
        className={cn(
          "stage relative overflow-hidden bg-black",
          docked ? "rounded-xl" : "rounded-3xl shadow-2xl shadow-black/60 ring-1 ring-white/10",
        )}
      >
        <video
          ref={videoRef}
          data-testid="live-player"
          controls
          playsInline
          className="aspect-video w-full bg-black"
        />
        {!docked && (
          <InfoBar
            visible={infoVisible}
            testId="live-info-bar"
            picture={channel.logo_url}
            pictureLabel={[channel.channel_number, channel.name].filter((part) => part != null).join(" ")}
            title={channel.now?.title ?? channel.name}
            details={
              channel.now
                ? [`${clock(channel.now.start_time)} – ${clock(channel.now.end_time)}`, channel.next ? `Next: ${channel.next.title}` : ""]
                    .filter(Boolean)
                    .join(" · ")
                : null
            }
            description={channel.now?.description ?? "Programme details aren't available."}
          />
        )}
        {!docked && canSkip && skipCountdown === null && (
          <button
            type="button"
            onClick={() => onSkipChannel?.("manual")}
            data-testid="skip-channel"
            className="pointer-events-auto absolute right-5 bottom-24 z-20 flex max-w-[min(100%-3rem,20rem)] items-center gap-2 rounded-full bg-black/70 px-5 py-2.5 text-sm font-semibold text-white shadow-xl ring-1 ring-white/25 backdrop-blur hover:bg-black/85"
          >
            <SkipForward size={16} aria-hidden />
            <span className="truncate">Next: {nextChannel!.name}</span>
          </button>
        )}
        {!docked && canSkip && skipCountdown !== null && nextChannel && (
          <div
            data-testid="skip-channel-countdown"
            className="pointer-events-auto absolute inset-x-5 bottom-24 z-20 flex flex-wrap items-center justify-between gap-3 rounded-2xl bg-black/80 p-4 ring-1 ring-white/20 backdrop-blur"
          >
            <span className="text-sm text-white/80">
              Next: <b className="text-white">{nextChannel.name}</b> in {skipCountdown}s
            </span>
            <span className="flex gap-2">
              <button
                type="button"
                onClick={() => setSkipCountdown(0)}
                className="rounded-full bg-white px-4 py-1.5 text-sm font-semibold text-black"
              >
                Skip now
              </button>
              <button
                type="button"
                onClick={() => setSkipCountdown(null)}
                className="rounded-full bg-white/10 px-4 py-1.5 text-sm text-white"
              >
                Stay
              </button>
            </span>
          </div>
        )}
      </div>

      {!docked && status && !error && (
        <p data-testid="live-player-status" className="flex items-center gap-2 text-sm text-white/60">
          <Info size={14} /> {status}
        </p>
      )}
      {error && (
        <p role="alert" data-testid="live-player-error" className="flex items-center gap-2 text-sm text-rose-300">
          <AlertTriangle size={16} className="shrink-0" /> {error}
        </p>
      )}
    </section>
  );
}
