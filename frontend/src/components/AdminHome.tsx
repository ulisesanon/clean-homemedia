"use client";

// Administrator home: analytics first, then People / Requests / a small
// library test. Regular living-room browsing stays on family profiles.

import { LivePlaylistPanel } from "@/components/LivePlaylistPanel";
import { PeopleView } from "@/components/PeopleView";
import { Player } from "@/components/Player";
import { ProfileMenu } from "@/components/ProfileMenu";
import { RequestsView } from "@/components/RequestsView";
import { DotLoader } from "@/components/ui/dot-loader";
import {
  getAdminAnalytics,
  getHealth,
  getLibraryStatus,
  getLiveChannels,
  getMedia,
  type AdminAnalytics,
  type Health,
  type LibraryStatus,
  type LiveChannelList,
  type MediaItem,
  type User,
} from "@/lib/api";
import { displayTitle } from "@/lib/library";
import { orbitFrames } from "@/lib/loader-frames";
import { plainError } from "@/lib/utils";
import { BarChart3, Clapperboard, Inbox, RefreshCw, Tv, UserCog } from "lucide-react";
import { useCallback, useEffect, useState } from "react";

type Tab = "analytics" | "people" | "requests" | "live" | "test";

const TABS: { id: Tab; label: string; Icon: typeof BarChart3 }[] = [
  { id: "analytics", label: "Analytics", Icon: BarChart3 },
  { id: "people", label: "People", Icon: UserCog },
  { id: "requests", label: "Requests", Icon: Inbox },
  { id: "live", label: "Live TV", Icon: Tv },
  { id: "test", label: "Test library", Icon: Clapperboard },
];

function formatWhen(iso: string | null): string {
  if (!iso) return "";
  try {
    return new Date(iso).toLocaleString(undefined, { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
  } catch {
    return "";
  }
}

function formatProgress(position: number, duration: number | null, completed: boolean): string {
  if (completed) return "Finished";
  if (!duration || duration <= 0) return `${Math.round(position / 60)} min in`;
  const pct = Math.min(100, Math.round((position / duration) * 100));
  return `${pct}%`;
}

function Stat({ label, value, hint }: { label: string; value: string | number; hint?: string }) {
  return (
    <div className="rounded-2xl bg-white/5 px-4 py-3 ring-1 ring-white/10">
      <p className="text-xs uppercase tracking-wide text-white/50">{label}</p>
      <p className="mt-1 text-2xl font-semibold tabular-nums text-white">{value}</p>
      {hint ? <p className="mt-1 text-xs text-white/40">{hint}</p> : null}
    </div>
  );
}

// The channel playlist lives here for the administrator, whose home is this
// dashboard rather than the living-room Live TV page (CodeRabbit).
function LiveTvSettings() {
  const [list, setList] = useState<LiveChannelList | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [reload, setReload] = useState(0);
  useEffect(() => {
    const controller = new AbortController();
    getLiveChannels(controller.signal).then(
      (next) => {
        setList(next);
        setError(null);
      },
      (err: unknown) => {
        if (!controller.signal.aborted) setError(plainError(err) || "Couldn't load Live TV.");
      },
    );
    return () => controller.abort();
  }, [reload]);
  return (
    <section aria-label="Live TV" className="space-y-4">
      <div>
        <h2 className="text-2xl font-bold tracking-tight text-white">Live TV</h2>
        <p className="mt-1 text-sm text-white/60">
          The channel playlist from your IPTV provider. Family profiles watch the channels on their Live TV page.
        </p>
      </div>
      {error && <p className="text-rose-300">{error}</p>}
      {list && (
        <>
          <LivePlaylistPanel configured={list.m3u_configured} onChanged={() => setReload((n) => n + 1)} />
          <p className="text-sm text-white/60">
            {list.m3u_configured ? `${list.channels.length} channels.` : "No playlist yet."}
          </p>
        </>
      )}
    </section>
  );
}

function AnalyticsPanel({
  data,
  health,
  libraryStatus,
  error,
  onRefresh,
  busy,
}: {
  data: AdminAnalytics | null;
  health: Health | null;
  libraryStatus: LibraryStatus | null;
  error: string | null;
  onRefresh: () => void;
  busy: boolean;
}) {
  if (error && !data) {
    return <p className="text-rose-300">{error}</p>;
  }
  if (!data) {
    return (
      <div className="flex items-center gap-3 text-sm text-white/60" aria-busy="true">
        <DotLoader frames={orbitFrames} duration={70} />
        Loading analytics…
      </div>
    );
  }

  const reqTotal = data.requests.sent + data.requests.pending + data.requests.failed + data.requests.available;

  return (
    <div className="space-y-8">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <h2 className="text-2xl font-bold tracking-tight text-white">Analytics</h2>
          <p className="mt-1 text-sm text-white/55">How the household library is doing.</p>
        </div>
        <button
          type="button"
          onClick={onRefresh}
          disabled={busy}
          className="inline-flex items-center gap-2 rounded-xl bg-white/10 px-3 py-2 text-sm text-white hover:bg-white/15 disabled:opacity-50"
        >
          <RefreshCw className={`h-4 w-4 ${busy ? "animate-spin" : ""}`} aria-hidden />
          Refresh
        </button>
      </div>
      {error ? <p className="text-sm text-amber-200/90">{error}</p> : null}

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Videos" value={data.library.videos} hint={`${data.library.movies} movies · ${data.library.shows} shows`} />
        <Stat label="Profiles" value={data.profiles.total} hint={`${data.profiles.adults} adults · ${data.profiles.kids} kids`} />
        <Stat label="Signed in now" value={data.sessions_active} />
        <Stat
          label="Live TV"
          value={data.live_tv.configured ? data.live_tv.channels : "Off"}
          hint={data.live_tv.configured ? "channels in playlist" : "Add a playlist on the Live TV page"}
        />
      </div>

      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <Stat label="Requests open" value={data.requests.sent + data.requests.pending} hint={`${reqTotal} total`} />
        <Stat label="TMDB metadata" value={data.downloaders.tmdb ? "On" : "Off"} />
        <Stat label="Radarr" value={data.downloaders.radarr ? "Connected" : "Not connected"} />
        <Stat label="Sonarr" value={data.downloaders.sonarr ? "Connected" : "Not connected"} />
      </div>

      <div className="grid gap-3 sm:grid-cols-2">
        <Stat
          label="Transcode"
          value={health?.transcode_hw_accel ?? "…"}
          hint={health ? `Media folder: ${health.media_dir}` : undefined}
        />
        <Stat
          label="Library scan"
          value={libraryStatus?.scanning ? "Scanning…" : "Idle"}
          hint={
            libraryStatus?.last_scan_finished
              ? `Last finished ${formatWhen(libraryStatus.last_scan_finished)}`
              : libraryStatus
                ? "No finished scan yet"
                : undefined
          }
        />
      </div>

      <section className="space-y-3">
        <h3 className="text-lg font-semibold text-white">Watching this week</h3>
        {data.recent_watching.length === 0 ? (
          <p className="text-sm text-white/50">Nothing watched in the last 7 days.</p>
        ) : (
          <ul className="divide-y divide-white/10 overflow-hidden rounded-2xl ring-1 ring-white/10">
            {data.recent_watching.map((row) => (
              <li key={`${row.media_id}-${row.profile}-${row.updated_at}`} className="flex flex-wrap items-baseline justify-between gap-2 bg-white/[0.03] px-4 py-3">
                <div className="min-w-0">
                  <p className="truncate font-medium text-white">{row.title}</p>
                  <p className="text-xs text-white/45">
                    {row.profile}
                    {row.updated_at ? ` · ${formatWhen(row.updated_at)}` : ""}
                  </p>
                </div>
                <p className="shrink-0 text-sm tabular-nums text-white/70">
                  {formatProgress(row.position_seconds, row.duration_seconds, row.completed)}
                </p>
              </li>
            ))}
          </ul>
        )}
      </section>

      <section className="space-y-3">
        <h3 className="text-lg font-semibold text-white">Most watched</h3>
        {data.top_titles.length === 0 ? (
          <p className="text-sm text-white/50">No watch history yet.</p>
        ) : (
          <ol className="space-y-2">
            {data.top_titles.map((row, i) => (
              <li key={row.media_id} className="flex items-center gap-3 rounded-2xl bg-white/5 px-4 py-3 ring-1 ring-white/10">
                <span className="w-6 text-center text-sm tabular-nums text-white/40">{i + 1}</span>
                <span className="min-w-0 flex-1 truncate text-white">{row.title}</span>
                <span className="shrink-0 text-xs text-white/50">
                  {row.watches} watch{row.watches === 1 ? "" : "es"}
                  {row.completions ? ` · ${row.completions} finished` : ""}
                </span>
              </li>
            ))}
          </ol>
        )}
      </section>
    </div>
  );
}

function TestLibrary() {
  const [items, setItems] = useState<MediaItem[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [playingId, setPlayingId] = useState<number | null>(null);
  const playing = items?.find((i) => i.id === playingId) ?? null;

  useEffect(() => {
    getMedia(true)
      .then(setItems)
      .catch((err: unknown) => setError(plainError(err) || "Couldn’t load the library."));
  }, []);

  return (
    <section className="space-y-4" aria-label="Test library">
      <div>
        <h2 className="text-2xl font-bold tracking-tight text-white">Test library</h2>
        <p className="mt-1 text-sm text-white/55">
          Quick playback check. Everyday watching belongs on a family profile.
        </p>
      </div>
      {error ? <p className="text-rose-300">{error}</p> : null}
      {!items && !error ? (
        <div className="flex items-center gap-3 text-sm text-white/60" aria-busy="true">
          <DotLoader frames={orbitFrames} duration={70} />
          Loading titles…
        </div>
      ) : null}
      {items && items.length === 0 ? <p className="text-sm text-white/50">No videos in the library yet.</p> : null}
      {playing ? (
        <div className="overflow-hidden rounded-2xl ring-1 ring-white/15">
          <Player item={playing} onClose={() => setPlayingId(null)} onProgressSaved={() => undefined} />
        </div>
      ) : null}
      {items && items.length > 0 ? (
        <ul className="max-h-[60vh] space-y-1 overflow-y-auto rounded-2xl ring-1 ring-white/10">
          {items.slice(0, 80).map((item) => (
            <li key={item.id}>
              <button
                type="button"
                onClick={() => setPlayingId(item.id)}
                className="flex w-full items-center justify-between gap-3 px-4 py-2.5 text-left hover:bg-white/10"
              >
                <span className="truncate text-sm text-white">{displayTitle(item)}</span>
                <span className="shrink-0 text-xs text-white/40">{item.media_type}</span>
              </button>
            </li>
          ))}
          {items.length > 80 ? (
            <li className="px-4 py-2 text-xs text-white/40">Showing first 80 of {items.length}.</li>
          ) : null}
        </ul>
      ) : null}
    </section>
  );
}

export function AdminHome({
  user,
  onSignedOut,
  onLostAdmin,
}: {
  user: User;
  onSignedOut: () => void;
  onLostAdmin?: () => void;
}) {
  const [tab, setTab] = useState<Tab>("analytics");
  const [data, setData] = useState<AdminAnalytics | null>(null);
  const [health, setHealth] = useState<Health | null>(null);
  const [libraryStatus, setLibraryStatus] = useState<LibraryStatus | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setBusy(true);
    setError(null);
    try {
      const [analytics, h, status] = await Promise.all([
        getAdminAnalytics(),
        getHealth().catch(() => null),
        getLibraryStatus().catch(() => null),
      ]);
      setData(analytics);
      setHealth(h);
      setLibraryStatus(status);
    } catch (err) {
      setError(plainError(err) || "Couldn’t load analytics.");
    } finally {
      setBusy(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="room min-h-screen text-white">
      <header className="sticky top-0 z-20 border-b border-white/10 bg-black/40 backdrop-blur-md">
        <div className="mx-auto flex max-w-5xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div>
            <p className="text-xs uppercase tracking-[0.2em] text-white/45">Administrator</p>
            <h1 className="font-[family-name:var(--font-display)] text-lg font-semibold tracking-tight">Fluker</h1>
          </div>
          <nav className="flex flex-wrap gap-1" aria-label="Admin sections">
            {TABS.map(({ id, label, Icon }) => {
              const on = tab === id;
              return (
                <button
                  key={id}
                  type="button"
                  onClick={() => setTab(id)}
                  aria-current={on ? "page" : undefined}
                  className={`inline-flex items-center gap-2 rounded-xl px-3 py-2 text-sm transition ${
                    on ? "bg-white text-black" : "text-white/70 hover:bg-white/10 hover:text-white"
                  }`}
                >
                  <Icon className="h-4 w-4" aria-hidden />
                  {label}
                </button>
              );
            })}
          </nav>
          <ProfileMenu user={user} onSignedOut={onSignedOut} />
        </div>
      </header>

      <main className="mx-auto max-w-5xl px-4 py-8 sm:px-6">
        {tab === "analytics" ? (
          <AnalyticsPanel data={data} health={health} libraryStatus={libraryStatus} error={error} onRefresh={() => void load()} busy={busy} />
        ) : null}
        {tab === "people" ? <PeopleView me={user} onLostAdmin={onLostAdmin} /> : null}
        {tab === "requests" ? <RequestsView /> : null}
        {tab === "live" ? <LiveTvSettings /> : null}
        {tab === "test" ? <TestLibrary /> : null}
      </main>
    </div>
  );
}
