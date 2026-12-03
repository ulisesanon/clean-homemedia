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

// Save ordering: when the player starts, this page asks the server for a
// playback session number (always increasing), and it numbers its own saves
// 1, 2, 3, ... The server keeps only the newest save: a higher session
// number wins (a newer page), and within a page a higher save number wins.
// So a slow, earlier save can't overwrite a newer one, from this page or an
// older one. No clock is involved, so a computer clock that's set back, or
// devices whose clocks differ, can't break saving. (See progress.py.)
let sessionNumber: number | null = null;
let sessionRequest: Promise<number | null> | null = null;
let lastSaveSeq = 0;

// Get this page's session number (asked once; asked again if it failed).
export function startPlaybackSession(): Promise<number | null> {
  if (!sessionRequest) {
    sessionRequest = call<{ session_number: number }>("/api/progress/session", { method: "POST" })
      .then((answer) => (sessionNumber = answer.session_number))
      .catch(() => {
        sessionRequest = null; // try again with the next save
        return null;
      });
  }
  return sessionRequest;
}

// The next save number, taken at the moment a position is read.
export const nextSaveSeq = () => ++lastSaveSeq;

// Saves where playback is. saveSeq comes from nextSaveSeq().
// keepalive: true lets the save finish even if the tab is closing. Used for
// the last save when the page is hidden or closed (see Player.tsx); it uses
// the session number already known, without waiting, so it's sent at once.
//
// A browser save is never sent without a session number. The server treats
// unnumbered saves like hand-made ones (always applied, outside the
// ordering), so a save sent before the number arrived could overwrite a
// newer one (found by a Greptile review). Instead:
//   - a normal save waits for the number; if it can't be had, the save
//     fails (the player shows "Couldn't save your place") and the next one
//     tries again;
//   - a tab-closing save with no number yet is skipped. That can only
//     happen in the first moment after the page opens, because the player
//     asks for its number as soon as it loads.
export async function saveProgress(
  id: number,
  positionSeconds: number,
  durationSeconds: number | null,
  saveSeq: number,
  options: { keepalive?: boolean } = {},
): Promise<Progress> {
  const session = options.keepalive ? sessionNumber : await startPlaybackSession();
  if (session === null) {
    throw new Error("couldn't start a playback session with the backend");
  }
  return call<Progress>(`/api/progress/${id}`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      position_seconds: positionSeconds,
      duration_seconds: durationSeconds,
      session_number: session,
      save_seq: saveSeq,
    }),
    keepalive: options.keepalive,
  });
}

export const directStreamUrl = (id: number) => `${API_URL}/api/stream/${id}/direct`;
