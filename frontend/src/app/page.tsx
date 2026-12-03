"use client";

// The home page. It shows whether the backend is reachable, has a
// "Scan Media" button that tells the backend to look through the media
// folder, lists every video in the catalog, and plays the one you pick
// (the player itself is in src/components/Player.tsx).
//
// "use client" (above) means this code runs in your browser, so it calls the
// backend at the same address you would type yourself: http://localhost:8000.

import { useCallback, useEffect, useState } from "react";
import Player from "@/components/Player";

// Where the backend lives. Set in docker-compose.yml; defaults to port 8000.
const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// The shapes of the backend's answers.
type Health = {
  status: string;
  transcode_hw_accel: string;
  media_dir: string;
};

type MediaItem = {
  id: number;
  title: string;
  file_path: string;
  duration_seconds: number | null;
  video_codec: string | null;
  audio_codec: string | null;
  width: number | null;
  height: number | null;
};

type ScanSummary = {
  files_found: number;
  added: number;
  updated: number;
  skipped: number;
  removed: number;
  errors: { file: string; error: string }[];
};

// Turns 125.4 seconds into "2:05", or 3725 into "1:02:05".
function formatDuration(seconds: number | null): string {
  if (seconds === null) return "unknown length";
  const total = Math.round(seconds);
  const h = Math.floor(total / 3600);
  const m = Math.floor((total % 3600) / 60);
  const s = String(total % 60).padStart(2, "0");
  return h > 0 ? `${h}:${String(m).padStart(2, "0")}:${s}` : `${m}:${s}`;
}

// Calls the backend and returns its JSON answer, or throws a readable error.
async function callApi<T>(path: string, method: "GET" | "POST" = "GET"): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, { method });
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: string } | null;
    throw new Error(body?.detail ?? `Backend answered with HTTP ${res.status}`);
  }
  return res.json() as Promise<T>;
}

function errorText(err: unknown): string {
  return err instanceof Error ? err.message : String(err);
}

export default function HomePage() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [media, setMedia] = useState<MediaItem[] | null>(null);
  const [mediaError, setMediaError] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const [scanResult, setScanResult] = useState<ScanSummary | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);
  // The video picked for playing (by its catalog id), if any.
  const [playingId, setPlayingId] = useState<number | null>(null);
  // Looked up from the current list, so the player closes if a rescan removed it.
  const playing = media?.find((item) => item.id === playingId) ?? null;

  // Fetch the catalog list from the backend.
  const loadMedia = useCallback(async () => {
    try {
      setMedia(await callApi<MediaItem[]>("/api/media"));
      setMediaError(null);
    } catch (err) {
      setMediaError(errorText(err));
    }
  }, []);

  // When the page opens: check the backend is alive, then load the catalog.
  useEffect(() => {
    callApi<Health>("/health")
      .then(setHealth)
      .catch((err: unknown) => setHealthError(errorText(err)));
    void loadMedia();
  }, [loadMedia]);

  // "Scan Media" button: ask the backend to scan, show the result, refresh the list.
  async function handleScan() {
    setScanning(true);
    setScanError(null);
    setScanResult(null);
    try {
      setScanResult(await callApi<ScanSummary>("/api/index/scan", "POST"));
      await loadMedia();
    } catch (err) {
      setScanError(errorText(err));
    } finally {
      setScanning(false);
    }
  }

  return (
    <main style={{ maxWidth: 760, margin: "0 auto", padding: "48px 16px" }}>
      <h1 style={{ marginTop: 0 }}>Media Server</h1>

      {/* Backend status */}
      {!health && !healthError && <p>Checking backend at {API_URL}…</p>}

      {healthError && (
        <p data-testid="backend-status" style={{ color: "#ff6b6b" }}>
          Backend unreachable at {API_URL}: {healthError}
        </p>
      )}

      {health && (
        <dl style={{ display: "grid", gridTemplateColumns: "auto 1fr", gap: "8px 16px" }}>
          <dt>Backend</dt>
          <dd data-testid="backend-status" style={{ margin: 0, color: "#51cf66" }}>
            Reachable ({health.status})
          </dd>
          <dt>Hardware transcoding</dt>
          <dd style={{ margin: 0 }}>{health.transcode_hw_accel}</dd>
          <dt>Media folder</dt>
          <dd style={{ margin: 0 }}>{health.media_dir}</dd>
        </dl>
      )}

      {/* Scan button and its result */}
      <h2 style={{ marginTop: 40 }}>Library</h2>
      <button
        type="button"
        onClick={handleScan}
        disabled={scanning}
        style={{
          padding: "10px 18px",
          fontSize: 16,
          borderRadius: 8,
          border: "none",
          background: scanning ? "#555" : "#4dabf7",
          color: "#111",
          cursor: scanning ? "wait" : "pointer",
        }}
      >
        {scanning ? "Scanning…" : "Scan Media"}
      </button>

      {scanError && (
        <p role="alert" style={{ color: "#ff6b6b" }}>
          Scan failed: {scanError}
        </p>
      )}

      {scanResult && (
        <div role="status" style={{ marginTop: 12 }}>
          <p style={{ margin: "0 0 4px" }}>
            Scan finished: found {scanResult.files_found} video
            {scanResult.files_found === 1 ? "" : "s"}, {scanResult.added} added,{" "}
            {scanResult.updated} updated, {scanResult.skipped} skipped, {scanResult.removed}{" "}
            removed (no longer in the folder).
          </p>
          {scanResult.errors.length > 0 && (
            <ul style={{ color: "#ffa94d", margin: 0 }}>
              {scanResult.errors.map((e) => (
                <li key={e.file}>
                  {e.file}: {e.error}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {/* The player, shown once a video is picked */}
      {playing && <Player apiUrl={API_URL} mediaId={playing.id} title={playing.title} />}

      {/* The catalog */}
      {mediaError && (
        <p style={{ color: "#ff6b6b" }}>Couldn&apos;t load the library: {mediaError}</p>
      )}

      {media && media.length === 0 && (
        <p style={{ color: "#aaa" }}>
          No videos yet. Put a video in the test-media folder, then click Scan Media.
        </p>
      )}

      {media && media.length > 0 && (
        <ul data-testid="media-list" style={{ listStyle: "none", padding: 0, marginTop: 20 }}>
          {media.map((item) => (
            <li
              key={item.id}
              style={{
                padding: "12px 0",
                borderTop: "1px solid #333",
                display: "flex",
                alignItems: "center",
                gap: 16,
              }}
            >
              <div style={{ flex: 1, minWidth: 0 }}>
                <div style={{ fontWeight: 600 }}>{item.title}</div>
                <div style={{ color: "#aaa", fontSize: 14, marginTop: 4 }}>
                  {item.width && item.height ? `${item.width}×${item.height}` : "unknown size"}
                  {" · "}
                  {item.video_codec ?? "unknown video"} / {item.audio_codec ?? "no audio"}
                  {" · "}
                  {formatDuration(item.duration_seconds)}
                </div>
              </div>
              <button
                type="button"
                onClick={() => setPlayingId(item.id)}
                aria-label={`Play ${item.title}`}
                aria-pressed={item.id === playingId}
                style={{
                  padding: "8px 14px",
                  borderRadius: 8,
                  border: "1px solid #4dabf7",
                  background: item.id === playingId ? "#4dabf7" : "transparent",
                  color: item.id === playingId ? "#111" : "#4dabf7",
                  cursor: "pointer",
                }}
              >
                {item.id === playingId ? "Playing" : "Play"}
              </button>
            </li>
          ))}
        </ul>
      )}
    </main>
  );
}
