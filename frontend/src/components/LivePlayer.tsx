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

import type Hls from "hls.js";
import { AlertTriangle, Info, Radio, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { DOCKED_FRAME, DockedBar } from "@/components/DockedBar";
import { apiUrl, type LiveChannel, liveStreamProblem, liveStreamUrl } from "@/lib/api";
import { cn } from "@/lib/utils";

type Props = {
  channel: LiveChannel;
  onClose: () => void;
  /** Shrunk to the corner while another tab is open (the channel keeps playing). */
  docked?: boolean;
  /** Back to the full player (from the corner). */
  onExpand?: () => void;
};

export function LivePlayer({ channel, onClose, docked = false, onExpand }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [status, setStatus] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const channelId = channel.id;
  const isHls = channel.is_hls;

  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;
    let hls: Hls | null = null;
    let cancelled = false; // set when another channel is picked meanwhile
    setError(null);
    setStatus("Tuning in…");
    const url = liveStreamUrl(channelId);

    // Playback failed: show the backend's reason if it has one, else `fallback`.
    async function explain(fallback: string) {
      const problem = await liveStreamProblem(channelId);
      if (!cancelled) setError(problem ?? fallback);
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
        const backend = apiUrl();
        const player = new HlsLibrary({
          liveDurationInfinity: true,
          // The playlist and its pieces come from this server (the backend
          // relays them, so provider addresses and logins never reach the
          // page), which needs the sign-in cookie. Anything else gets none.
          xhrSetup: (xhr, address) => {
            if (address.startsWith(backend)) xhr.withCredentials = true;
          },
        });
        hls = player;
        player.on(HlsLibrary.Events.ERROR, (_event, data) => {
          if (!data.fatal) return; // hls.js retries small problems by itself
          player.destroy();
          hls = null; // already cleaned up; the cleanup below must not do it twice
          void explain(`This channel stopped playing (${data.details}). It may have gone offline; try again.`);
        });
        player.loadSource(url);
        player.attachMedia(video);
      } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
        video.src = url; // Safari plays HLS natively
      } else {
        setError("This browser can't play HLS channels.");
      }
    }

    load(video).catch((err: unknown) => {
      if (!cancelled) setError(err instanceof Error ? err.message : String(err));
    });

    // The browser's own player failed (continuous streams, or Safari HLS).
    const handleError = () => {
      if (cancelled || video.getAttribute("src") === null) return; // emptied during cleanup
      void explain(
        "This channel's video format can't be played in this browser (common for MPEG-TS streams). " +
          "Try a channel with an .m3u8 (HLS) address, or open it in VLC.",
      );
    };
    const handlePlaying = () => setStatus("Live");
    // Start playing as soon as there's enough video. Browsers may block
    // starting with sound until you've clicked play; then say so instead of
    // showing "Tuning in…" for ever.
    const handleCanPlay = () => {
      if (!video.paused) return;
      video.play().catch(() => {
        if (!cancelled) setStatus("Ready: press play ▶ to start (your browser didn't allow it to start by itself).");
      });
    };
    video.addEventListener("error", handleError);
    video.addEventListener("playing", handlePlaying);
    video.addEventListener("canplay", handleCanPlay);

    // Switching channel or closing: stop the video. The browser then closes
    // its connection, and the backend closes the one to the channel.
    return () => {
      cancelled = true;
      video.removeEventListener("error", handleError);
      video.removeEventListener("playing", handlePlaying);
      video.removeEventListener("canplay", handleCanPlay);
      hls?.destroy();
      video.removeAttribute("src");
      video.load();
    };
  }, [channelId, isHls]);

  return (
    <section id="live-player" className={docked ? DOCKED_FRAME : "space-y-4"} aria-label="Live TV player">
      {docked ? (
        <DockedBar label="Live TV" title={channel.name} onExpand={onExpand} onClose={onClose} />
      ) : (
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <p className="flex items-center gap-2 text-xs font-semibold tracking-widest text-rose-300 uppercase">
            <Radio size={14} /> Live TV
          </p>
          <h2 className="text-3xl font-bold tracking-tight text-white">
            {channel.channel_number != null && <span className="mr-2 text-white/40">{channel.channel_number}</span>}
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

      <div className={cn("stage overflow-hidden bg-black", docked ? "rounded-xl" : "rounded-3xl shadow-2xl shadow-black/60 ring-1 ring-white/10")}>
        <video
          ref={videoRef}
          data-testid="live-player"
          controls
          playsInline
          className="aspect-video w-full bg-black"
        />
      </div>

      {!docked && status && !error && (
        <p data-testid="live-player-status" className="flex items-center gap-2 text-sm text-white/50">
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
