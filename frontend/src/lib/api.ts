// Everything the web page asks the backend, in one place.

// Where the backend lives. Set in docker-compose.yml; defaults to port 8000.
export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

// The shapes of the backend's answers.
export type Health = {
  status: string;
  transcode_hw_accel: string;
  media_dir: string;
};

export type MediaItem = {
  id: number;
  title: string;
  file_path: string;
  container_format: string | null;
  duration_seconds: number | null;
  video_codec: string | null;
  audio_codec: string | null;
  width: number | null;
  height: number | null;
  file_size_bytes: number;
  position_seconds: number;
  completed: boolean;
  progress_updated_at: string | null;
};

export type ScanSummary = {
  files_found: number;
  added: number;
  updated: number;
  skipped: number;
  removed: number;
  errors: { file: string; error: string }[];
};

export type Progress = {
  media_id: number;
  position_seconds: number;
  duration_seconds: number | null;
  completed: boolean;
  updated_at: string | null;
};

export type HlsInfo = {
  playlist_url: string;
  segment_count: number;
  cached: boolean;
};

// Calls the backend and returns its answer, or throws an error with a
// readable message (the backend's own explanation when it gives one).
async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_URL}${path}`, init);
  if (!res.ok) {
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : null;
    throw new ApiError(detail ?? `The backend answered with HTTP ${res.status}`, res.status);
  }
  return res.json() as Promise<T>;
}

// An error answer from the backend, with its HTTP status (e.g. 409).
export class ApiError extends Error {
  constructor(
    message: string,
    public status: number,
  ) {
    super(message);
  }
}

export const getHealth = () => call<Health>("/health");
export const getMedia = () => call<MediaItem[]>("/api/media");
export const scanMedia = () => call<ScanSummary>("/api/index/scan", { method: "POST" });
export const prepareHls = (id: number) => call<HlsInfo>(`/api/stream/${id}/hls`, { method: "POST" });
export const getProgress = (id: number) => call<Progress>(`/api/progress/${id}`);

// The time right now in milliseconds, for ordering progress saves. Unlike
// Date.now(), it never goes backward while the page is open (even if the
// computer's clock is adjusted), but it still counts from the same starting
// point as the real clock, so a later page load gives later times.
export const playerClock = () => Math.round(performance.timeOrigin + performance.now());

// Saves where playback is. capturedAtMs is when the position was read
// (playerClock); the server ignores a save older than the one it has, so a
// slow earlier save can't overwrite a newer one.
// keepalive: true lets the save finish even if the tab is closing. Used for
// the last save when the page is hidden or closed (see Player.tsx).
export const saveProgress = (
  id: number,
  positionSeconds: number,
  durationSeconds: number | null,
  capturedAtMs: number,
  options: { keepalive?: boolean } = {},
) =>
  call<Progress>(`/api/progress/${id}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      position_seconds: positionSeconds,
      duration_seconds: durationSeconds,
      client_time_ms: capturedAtMs,
    }),
    keepalive: options.keepalive,
  });

export const directStreamUrl = (id: number) => `${API_URL}/api/stream/${id}/direct`;
