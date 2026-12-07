// Everything the web page asks the backend, in one place.

// Where the backend lives. Normally worked out from the page's own address
// (same computer name, port 8000), so it also works when the page is opened
// from a phone, a TV or another computer at home. NEXT_PUBLIC_API_URL can
// override it (e.g. behind a reverse proxy).
export function apiUrl(): string {
  const configured = process.env.NEXT_PUBLIC_API_URL;
  if (configured && configured !== "auto") return configured;
  if (typeof window === "undefined") return "http://localhost:8000";
  return `${window.location.protocol}//${window.location.hostname}:8000`;
}

// The shapes of the backend's answers.
export type Health = {
  status: string;
  transcode_hw_accel: string;
  transcode_hw_accel_requested?: string;
  media_dir: string;
};

export type Chapter = { title: string; start: number; end: number | null };

export type AudioTrack = {
  index: number;
  language: string | null;
  title: string | null;
  codec: string | null;
  default: boolean;
  channels?: number | null;
};

export type SubtitleTrack = {
  id: string; // "e0" = inside the file, "x0" = a file next to it
  kind: "embedded" | "external";
  index: number;
  language: string | null;
  title: string | null;
  codec: string | null;
  supported: boolean;
  default?: boolean;
};

export type MediaItem = {
  id: number;
  title: string;
  // e.g. "mp4" or "mkv" (the server keeps the file's path to itself).
  file_extension: string;
  container_format: string | null;
  duration_seconds: number | null;
  video_codec: string | null;
  audio_codec: string | null;
  width: number | null;
  height: number | null;
  file_size_bytes: number;
  added_at: string | null;
  media_type: "movie" | "episode";
  show_title: string | null;
  season_number: number | null;
  episode_number: number | null;
  year: number | null;
  tmdb_id: number | null;
  tmdb_type: "movie" | "tv" | null;
  metadata_title: string | null;
  episode_title: string | null;
  overview: string | null;
  poster_path: string | null;
  backdrop_path: string | null;
  genres: string[] | null;
  cast_names: string[] | null;
  rating: number | null;
  certification: string | null;
  trailer_key: string | null;
  position_seconds: number;
  completed: boolean;
  progress_updated_at: string | null;
  // How many times you finished it (kept when you start it again), and when last.
  times_finished: number;
  last_finished_at: string | null;
  hidden: boolean;
};

export type Progress = {
  media_id: number;
  position_seconds: number;
  duration_seconds: number | null;
  completed: boolean;
  updated_at: string | null;
  times_finished: number;
  last_finished_at: string | null;
};

export type HlsInfo = {
  playlist_url: string;
  segment_count: number;
  cached: boolean;
  converting: boolean; // true while the rest is still being converted (watch meanwhile)
  audio_track: number;
  max_height: number | null;
};

export type Quality = "original" | "1080" | "720" | "480";

export type LibraryStatus = {
  scanning: boolean;
  generation: number;
  last_scan_finished: string | null;
  watching_folder: boolean;
  rescan_seconds: number;
};

export type User = {
  id: number;
  username: string;
  display_name: string;
  is_admin: boolean;
  is_kid: boolean;
  max_rating_level: number;
  avatar_color?: string;
  uses_pin?: boolean;
  // Signs in with the password from before PINs (until a PIN is set).
  password_login?: boolean;
};

export type PublicProfile = {
  id: number;
  display_name: string;
  is_kid: boolean;
  is_admin: boolean;
  avatar_color: string;
  uses_pin: boolean;
  // Signs in with the password from before PINs (until a PIN is set).
  password_login?: boolean;
};

export type AuthStatus = { user: User | null; needs_setup: boolean; admin_search_unlocked: boolean };

// Told when the backend says "sign in first" (e.g. the sign-in expired), so
// the page can show the sign-in screen again.
export const SIGNED_OUT_EVENT = "media-server:signed-out";

// Calls the backend and returns its answer, or throws an error with a
// readable message (the backend's own explanation when it gives one).
// The sign-in cookie is sent with every request ("credentials: include").
async function call<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${apiUrl()}${path}`, { credentials: "include", ...init });
  if (!res.ok) {
    if (res.status === 401 && typeof window !== "undefined" && !path.startsWith("/api/auth/")) {
      window.dispatchEvent(new Event(SIGNED_OUT_EVENT));
    }
    const body = (await res.json().catch(() => null)) as { detail?: unknown } | null;
    const detail = typeof body?.detail === "string" ? body.detail : null;
    throw new ApiError(detail ?? `The backend answered with HTTP ${res.status}`, res.status);
  }
  return res.json() as Promise<T>;
}

const json = (method: string, body: unknown): RequestInit => ({
  method,
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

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
// Match the catalog version in backend/app/routes_library.py.
export const getMedia = (includeHidden = false) =>
  call<MediaItem[]>(`/api/media?version=2${includeHidden ? "&include_hidden=true" : ""}`);
// Chapters and track lists come per video (the library list leaves them out).
export type MediaTracks = {
  media_id: number;
  chapters: Chapter[];
  audio_tracks: AudioTrack[];
  subtitle_tracks: SubtitleTrack[];
};
export const getTracks = (id: number, signal?: AbortSignal) => call<MediaTracks>(`/api/media/${id}/tracks`, { signal });
export const getLibraryStatus = () => call<LibraryStatus>("/api/library/status");
export const setWatched = (id: number, watched: boolean) =>
  call<Progress>(`/api/media/${id}/watched`, json("PUT", { watched }));
export const setHidden = (id: number, hidden: boolean) =>
  call<{ hidden: boolean }>(`/api/media/${id}/hidden`, json("PUT", { hidden }));
export const prepareHls = (id: number, audio = 0, quality: Quality = "original") =>
  call<HlsInfo>(`/api/stream/${id}/hls?audio=${audio}&quality=${quality}`, { method: "POST" });
export const subtitleUrl = (id: number, trackId: string) => `${apiUrl()}/api/media/${id}/subtitles/${trackId}.vtt`;

// Sign-in and people (profile tiles + PIN).
export const getAuthStatus = () => call<AuthStatus>("/api/auth/status");
export const listProfiles = () => call<{ profiles: PublicProfile[]; needs_setup: boolean }>("/api/auth/profiles");
export const addHouseholdProfile = (profile: {
  display_name: string;
  pin?: string | null;
  is_kid: boolean;
  max_rating_level: number;
}) =>
  call<User>("/api/auth/profiles", json("POST", { ...profile, pin: profile.pin || null }));
export const setupFirstAccount = (displayName: string, pin: string | null, setupCode: string) =>
  call<{ user: User; must_set_pin: boolean }>(
    "/api/auth/setup",
    json("POST", { display_name: displayName, pin: pin || null, setup_code: setupCode }),
  );
// password: only for profiles that still use their password from before PINs.
export const signInProfile = (profileId: number, pin?: string, password?: string) =>
  call<{ user: User; must_set_pin: boolean }>(
    "/api/auth/login",
    json("POST", { profile_id: profileId, ...(pin ? { pin } : {}), ...(password ? { password } : {}) }),
  );
// An administrator left without a PIN (early test versions) sets one with
// the setup code from the server's log; an admin tile never opens with a tap.
export const setAdminPinWithSetupCode = (adminProfileId: number, setupCode: string, pin: string) =>
  call<{ user: User; must_set_pin: boolean }>(
    "/api/auth/admin-pin",
    json("POST", { admin_profile_id: adminProfileId, setup_code: setupCode, pin }),
  );
export const signOut = () => call<{ signed_out: boolean }>("/api/auth/logout", { method: "POST" });
// Changing or clearing your own PIN needs your current PIN (or old password)
// when you have one; leave it null on an open profile.
export const changeOwnPin = (currentPin: string | null, pin: string) =>
  call<User>("/api/auth/password", json("POST", { current_pin: currentPin, pin }));
export const clearOwnPin = (currentPin: string | null) =>
  call<User>("/api/auth/password", json("POST", { current_pin: currentPin, clear_pin: true }));
export const listAdmins = () => call<{ admins: PublicProfile[] }>("/api/auth/admins");
export const unlockAdminSearch = (adminProfileId: number, pin?: string) =>
  call<{ admin_search_unlocked: boolean }>(
    "/api/auth/admin-unlock",
    json("POST", { admin_profile_id: adminProfileId, pin: pin || null }),
  );
export const lockAdminSearch = () =>
  call<{ admin_search_unlocked: boolean }>("/api/auth/admin-unlock/logout", { method: "POST" });
export const resetPinWithAdmin = (
  profileId: number,
  adminProfileId: number,
  adminPin: string | null,
  newPin: string | null,
  clearPin = false,
) =>
  call<{ ok: boolean; profile: User }>(
    "/api/auth/reset-pin",
    json("POST", {
      profile_id: profileId,
      admin_profile_id: adminProfileId,
      admin_pin: adminPin,
      new_pin: newPin,
      clear_pin: clearPin,
    }),
  );
export type AdminAnalytics = {
  library: { movies: number; episodes: number; shows: number; videos: number };
  profiles: { total: number; adults: number; kids: number };
  sessions_active: number;
  recent_watching: {
    media_id: number;
    title: string;
    profile: string;
    completed: boolean;
    position_seconds: number;
    duration_seconds: number | null;
    updated_at: string | null;
  }[];
  top_titles: { media_id: number; title: string; watches: number; completions: number }[];
  requests: { sent: number; pending: number; failed: number; available: number };
  live_tv: { configured: boolean; channels: number };
  downloaders: { tmdb: boolean; radarr: boolean; sonarr: boolean };
};

export const getAdminAnalytics = () => call<AdminAnalytics>("/api/admin/analytics");
export const listUsers = () => call<User[]>("/api/users");
export const addUser = (user: {
  display_name: string;
  pin?: string | null;
  is_admin: boolean;
  is_kid: boolean;
  max_rating_level: number;
}) => call<User>("/api/users", json("POST", { ...user, pin: user.pin || null }));
export const changeUser = (
  id: number,
  changes: Partial<Omit<User, "id" | "username">> & { pin?: string; clear_pin?: boolean },
) => call<User>(`/api/users/${id}`, json("PATCH", changes));
export const makeAdmin = (id: number) => call<User>(`/api/users/${id}/make-admin`, { method: "POST" });
export const revokeAdmin = (id: number) => call<User>(`/api/users/${id}/revoke-admin`, { method: "POST" });
export const removeUser = (id: number) => call<{ deleted: boolean }>(`/api/users/${id}`, { method: "DELETE" });

// Search and requests.
export type RequestInfo = {
  id: number;
  tmdb_id: number;
  media_type: "movie" | "tv";
  title: string;
  year: number | null;
  poster_path: string | null;
  status: "sent" | "pending" | "failed" | "available";
  detail: string | null;
  created_at: string;
};

export type OnlineResult = {
  tmdb_id: number;
  media_type: "movie" | "tv";
  title: string;
  year: number | null;
  overview: string | null;
  poster_path: string | null;
  in_library: boolean;
  request: RequestInfo | null;
};

export type LibraryHit = { kind: "movie"; media_id: number; title: string } | { kind: "show"; show_key?: string; show_title: string; title: string };

export type SearchResults = {
  library: LibraryHit[];
  online: OnlineResult[];
  online_error: string | null;
  can_request: boolean;
  tmdb: boolean;
  radarr: boolean;
  sonarr: boolean;
};

export const search = (query: string, signal?: AbortSignal) =>
  call<SearchResults>(`/api/search?q=${encodeURIComponent(query)}`, { signal });
export const requestTitle = (tmdbId: number, mediaType: "movie" | "tv") =>
  call<RequestInfo>("/api/requests", json("POST", { tmdb_id: tmdbId, media_type: mediaType }));
export const listRequests = () =>
  call<{ requests: RequestInfo[]; tmdb: boolean; radarr: boolean; sonarr: boolean }>("/api/requests");

// TMDB pictures, served (and kept) by this server, so browsing works offline
// and the browser never contacts TMDB itself (see backend/app/images.py).
export const tmdbImage = (path: string | null, size: "w185" | "w342" | "w780" | "w1280" = "w342") =>
  path ? `${apiUrl()}/api/images/${size}/${encodeURIComponent(path.replace(/^\//, ""))}` : null;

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

export const directStreamUrl = (id: number) => `${apiUrl()}/api/stream/${id}/direct`;

// ---------------------------------------------------------------------------
// Live TV (Slice 2). The backend reads your channel playlist (M3U) and
// programme guide (XMLTV); see backend/app/livetv.py.
// ---------------------------------------------------------------------------

export type GuideEntry = {
  id: number;
  channel_id: number;
  title: string;
  description: string | null;
  start_time: string; // UTC, e.g. "2026-12-03T18:00:00Z"
  end_time: string;
};

export type LiveChannel = {
  id: number;
  name: string;
  channel_number: number | null;
  group_title: string | null;
  logo_url: string | null;
  tvg_id: string | null;
  is_hls: boolean; // true = an HLS stream (played with hls.js), false = a continuous stream
  now: GuideEntry | null;
  next: GuideEntry | null;
};

export type LiveChannelList = {
  m3u_configured: boolean;
  xmltv_configured: boolean;
  channels: LiveChannel[];
};

export type LiveTvRefreshSummary = {
  status: "ok" | "partial" | "not_configured" | "error";
  m3u_configured: boolean;
  xmltv_configured: boolean;
  channels_count: number;
  guide_entries_count: number;
  warnings: string[];
  errors: string[];
};

export const getLiveChannels = (signal?: AbortSignal) =>
  call<LiveChannelList>("/api/livetv/channels", { signal });
export const refreshLiveTv = () => call<LiveTvRefreshSummary>("/api/livetv/refresh", { method: "POST" });
// Where the channel list comes from: a link or file added on the Live TV
// page, the .env file's LIVE_TV_M3U_URL, or nothing yet. Administrators only.
// The address is shortened by the backend (no login), never shown in full.
export type LivePlaylistInfo = {
  origin: "url" | "file" | "env" | "none";
  address: string | null;
  file_name: string | null;
  updated_at: string | null;
  env_configured: boolean;
};

export const getLivePlaylist = () => call<LivePlaylistInfo>("/api/livetv/playlist");
export const setLivePlaylistUrl = (url: string) =>
  call<LiveTvRefreshSummary>("/api/livetv/playlist/url", json("PUT", { url }));
export const uploadLivePlaylist = (file: File) =>
  call<LiveTvRefreshSummary>(`/api/livetv/playlist/file?name=${encodeURIComponent(file.name)}`, {
    method: "PUT",
    headers: { "Content-Type": "application/octet-stream" },
    body: file,
  });
export const removeLivePlaylist = () => call<LiveTvRefreshSummary>("/api/livetv/playlist", { method: "DELETE" });
export const liveStreamUrl = (channelId: number) => `${apiUrl()}/api/livetv/stream/${channelId}`;

// Why a channel just failed to play, in the backend's words (e.g. "The
// channel didn't answer in time"), or null if the backend saw no problem
// (then the trouble was in the browser, e.g. a video format it can't decode).
// Asking doesn't connect to the channel again: the backend remembers the
// last failure for a minute.
export async function liveStreamProblem(channelId: number): Promise<string | null> {
  try {
    const answer = await call<{ detail: string | null }>(`/api/livetv/channels/${channelId}/last-error`);
    return answer.detail;
  } catch {
    return null;
  }
}

// ---------------------------------------------------------------------------
// Watch Party (see backend/app/watchparty.py)
// ---------------------------------------------------------------------------

export type PartyMember = { id: number; display_name: string; connected: boolean };

export type PartyRoom = {
  room_code: string;
  media: { id: number; title: string | null; duration_seconds: number | null };
  host_label: string | null;
  is_playing: boolean;
  position_seconds: number;
  updated_at: string;
  current_position_seconds: number;
  server_timestamp: string;
  state_version: number;
  members: PartyMember[];
};

export const createParty = (mediaId: number) =>
  call<{ room: PartyRoom; member: { id: number; display_name: string } }>(
    "/api/watchparty/rooms",
    json("POST", { media_id: mediaId }),
  );
export const getParty = (code: string) => call<PartyRoom>(`/api/watchparty/rooms/${encodeURIComponent(code)}`);
export function partySocketUrl(code: string, memberId: number | null, clientId: string): string {
  const url = new URL(`/api/watchparty/ws/${encodeURIComponent(code)}`, apiUrl());
  url.protocol = url.protocol === "https:" ? "wss:" : "ws:";
  if (memberId) url.searchParams.set("member_id", String(memberId));
  url.searchParams.set("client_id", clientId);
  return url.toString();
}
