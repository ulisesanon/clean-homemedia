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

import { useEffect, useRef, useState } from "react";
import type Hls from "hls.js";

type Mode = "direct" | "hls";

type Props = {
  apiUrl: string;
  mediaId: number;
  title: string;
};

// Plain-English meanings of the browser's video error codes.
const MEDIA_ERRORS: Record<number, string> = {
  1: "Playback was stopped.",
  2: "A network error interrupted the video.",
  3: "The browser couldn't decode this video.",
  4: "The browser can't play this file's format. Try HLS instead.",
};

export default function Player({ apiUrl, mediaId, title }: Props) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [mode, setMode] = useState<Mode>("direct");
  const [status, setStatus] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  // Whenever the video or the mode changes, (re)load the player.
  useEffect(() => {
    const video = videoRef.current;
    if (!video) return;

    let hls: Hls | null = null;
    let cancelled = false; // set when the user picks something else meanwhile
    setError(null);

    async function load(video: HTMLVideoElement) {
      if (mode === "direct") {
        setStatus("Direct stream: playing the original file.");
        video.src = `${apiUrl}/api/stream/${mediaId}/direct`;
        return;
      }

      // HLS: ask the backend to prepare (convert) the video first.
      setStatus("Preparing HLS… the first time, this converts the whole video and can take a while.");
      const res = await fetch(`${apiUrl}/api/stream/${mediaId}/hls`, { method: "POST" });
      if (cancelled) return;
      if (!res.ok) {
        const body = (await res.json().catch(() => null)) as { detail?: string } | null;
        throw new Error(body?.detail ?? `HLS preparation failed (HTTP ${res.status})`);
      }
      const info = (await res.json()) as { playlist_url: string; segment_count: number; cached: boolean };
      const playlist = `${apiUrl}${info.playlist_url}`;
      setStatus(
        `HLS ready: ${info.segment_count} segments${info.cached ? " (from the cache)" : " (just converted)"}.`,
      );

      // hls.js is loaded only when needed, so the page stays light.
      const { default: HlsLibrary } = await import("hls.js");
      if (cancelled) return;
      if (HlsLibrary.isSupported()) {
        hls = new HlsLibrary();
        hls.on(HlsLibrary.Events.ERROR, (_event, data) => {
          if (data.fatal) setError(`HLS playback failed: ${data.details}`);
        });
        hls.loadSource(playlist);
        hls.attachMedia(video);
      } else if (video.canPlayType("application/vnd.apple.mpegurl")) {
        video.src = playlist; // Safari plays HLS natively
      } else {
        throw new Error("This browser can't play HLS.");
      }
    }

    load(video).catch((err: unknown) => {
      if (!cancelled) setError(err instanceof Error ? err.message : String(err));
    });

    // Clean up when switching video or mode, or leaving the page.
    return () => {
      cancelled = true;
      hls?.destroy();
      video.removeAttribute("src");
      video.load();
    };
  }, [apiUrl, mediaId, mode]);

  return (
    <section style={{ marginTop: 24 }}>
      <h3 style={{ margin: "0 0 8px" }}>Now playing: {title}</h3>

      <div role="radiogroup" aria-label="Playback mode" style={{ display: "flex", gap: 16, marginBottom: 8 }}>
        {(["direct", "hls"] as const).map((m) => (
          <label key={m} style={{ cursor: "pointer" }}>
            <input
              type="radio"
              name="playback-mode"
              value={m}
              checked={mode === m}
              onChange={() => setMode(m)}
            />{" "}
            {m === "direct" ? "Direct stream" : "HLS (converted)"}
          </label>
        ))}
      </div>

      <video
        ref={videoRef}
        data-testid="player"
        controls
        playsInline
        style={{ width: "100%", maxHeight: 420, background: "#000", borderRadius: 8 }}
        onError={(e) => {
          const code = e.currentTarget.error?.code;
          // Ignore errors from clearing the player during cleanup.
          if (code && e.currentTarget.getAttribute("src") !== null) {
            setError(MEDIA_ERRORS[code] ?? "The video couldn't be played.");
          }
        }}
      />

      {status && !error && (
        <p data-testid="player-status" style={{ color: "#aaa", margin: "8px 0 0" }}>
          {status}
        </p>
      )}
      {error && (
        <p role="alert" data-testid="player-error" style={{ color: "#ff6b6b", margin: "8px 0 0" }}>
          {error}
        </p>
      )}
    </section>
  );
}
