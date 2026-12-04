"use client";

// The home page, tvOS-style: a floating navigation bar, the backend's
// status, the player (once you pick a video), the library as a grid of
// cards with a "Scan Media" button, and Live TV (channels with Now/Next and
// a "Refresh Guide" button).
//
// The pieces live in src/components/ (MediaCard, Player, ScanPanel,
// StatusPill, LiveTvSection, LivePlayer) and src/components/ui/ (the navigation bar and dot loader).
// All calls to the backend are in src/lib/api.ts.
//
// "use client" (above) means this code runs in your browser, so it calls the
// backend at the same address you would type yourself: http://localhost:8000.

import { Activity, Clapperboard, Library, Tv } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { LivePlayer } from "@/components/LivePlayer";
import { LiveTvSection } from "@/components/LiveTvSection";
import { MediaCard } from "@/components/MediaCard";
import { Player } from "@/components/Player";
import { ScanPanel } from "@/components/ScanPanel";
import { StatusPill } from "@/components/StatusPill";
import { NavBar, type NavItem } from "@/components/ui/tubelight-navbar";
import {
  getHealth,
  getLiveChannels,
  getMedia,
  refreshLiveTv,
  scanMedia,
  type Health,
  type LiveChannel,
  type LiveChannelList,
  type LiveTvRefreshSummary,
  type MediaItem,
  type Progress,
  type ScanSummary,
} from "@/lib/api";

const NAV_ITEMS: NavItem[] = [
  { name: "Library", url: "#library", icon: Library },
  { name: "Now Playing", url: "#player", icon: Clapperboard },
  { name: "Live TV", url: "#livetv", icon: Tv },
  { name: "Status", url: "#status", icon: Activity },
];

const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));

export default function HomePage() {
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [media, setMedia] = useState<MediaItem[] | null>(null);
  const [mediaError, setMediaError] = useState<string | null>(null);
  const [scanning, setScanning] = useState(false);
  const [scanResult, setScanResult] = useState<ScanSummary | null>(null);
  const [scanError, setScanError] = useState<string | null>(null);
  // The video picked for playing (by its catalog id), if any. Looked up from
  // the current list, so the player closes if a rescan removed it.
  const [playingId, setPlayingId] = useState<number | null>(null);
  const playing = media?.find((item) => item.id === playingId) ?? null;

  // Live TV: the channel list, the Refresh Guide button's state, and the
  // channel being watched (if any).
  const [live, setLive] = useState<LiveChannelList | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [liveRefreshing, setLiveRefreshing] = useState(false);
  const [liveResult, setLiveResult] = useState<LiveTvRefreshSummary | null>(null);
  const [liveRefreshError, setLiveRefreshError] = useState<string | null>(null);
  const [watchingId, setWatchingId] = useState<number | null>(null);
  const watching = live?.channels.find((channel) => channel.id === watchingId) ?? null;

  const loadMedia = useCallback(async () => {
    try {
      setMedia(await getMedia());
      setMediaError(null);
    } catch (err) {
      setMediaError(errorText(err));
    }
  }, []);

  const loadLive = useCallback(async () => {
    try {
      setLive(await getLiveChannels());
      setLiveError(null);
    } catch (err) {
      setLiveError(errorText(err));
    }
  }, []);

  // When the page opens: check the backend is alive, then load the library
  // and the Live TV channels.
  useEffect(() => {
    getHealth()
      .then(setHealth)
      .catch((err: unknown) => setHealthError(errorText(err)));
    void loadMedia();
    void loadLive();
  }, [loadMedia, loadLive]);

  async function handleLiveRefresh() {
    setLiveRefreshing(true);
    setLiveRefreshError(null);
    setLiveResult(null);
    try {
      setLiveResult(await refreshLiveTv());
      await loadLive();
    } catch (err) {
      setLiveRefreshError(errorText(err));
    } finally {
      setLiveRefreshing(false);
    }
  }

  // Watching a channel stops the library video (and the other way round),
  // so only one thing plays at a time.
  function watch(channel: LiveChannel) {
    setPlayingId(null);
    setWatchingId(channel.id);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  async function handleScan() {
    setScanning(true);
    setScanError(null);
    setScanResult(null);
    try {
      setScanResult(await scanMedia());
      await loadMedia();
    } catch (err) {
      setScanError(errorText(err));
    } finally {
      setScanning(false);
    }
  }

  // The player saved your place: update that card's progress bar.
  const handleProgressSaved = useCallback((p: Progress) => {
    setMedia((items) =>
      items?.map((item) =>
        item.id === p.media_id
          ? { ...item, position_seconds: p.position_seconds, completed: p.completed, progress_updated_at: p.updated_at }
          : item,
      ) ?? items,
    );
  }, []);

  function play(id: number) {
    setWatchingId(null);
    setPlayingId(id);
    document.getElementById("player")?.scrollIntoView({ behavior: "smooth", block: "start" });
  }

  return (
    <>
      <NavBar items={NAV_ITEMS} />

      <main className="mx-auto max-w-6xl space-y-12 px-4 pt-24 pb-16 sm:px-8">
        <header className="flex flex-wrap items-center justify-between gap-4">
          <h1 className="text-4xl font-bold tracking-tight text-white">Media Server</h1>
          <StatusPill health={health} error={healthError} />
        </header>

        {watching && <LivePlayer channel={watching} onClose={() => setWatchingId(null)} />}

        {playing ? (
          <Player item={playing} onProgressSaved={handleProgressSaved} />
        ) : (
          <div id="player" className="rounded-3xl bg-surface p-8 text-center text-white/50 ring-1 ring-white/10">
            Pick a video below to start watching.
          </div>
        )}

        <section id="library" className="space-y-6" aria-label="Library">
          <div className="flex flex-wrap items-end justify-between gap-4">
            <h2 className="text-2xl font-bold tracking-tight text-white">Library</h2>
            {media && (
              <span className="text-sm text-white/40">
                {media.length} video{media.length === 1 ? "" : "s"}
              </span>
            )}
          </div>

          <ScanPanel scanning={scanning} result={scanResult} error={scanError} onScan={handleScan} />

          {mediaError && <p className="text-rose-300">Couldn&apos;t load the library: {mediaError}</p>}

          {media && media.length === 0 && (
            <p className="text-white/50">No videos yet. Put a video in the test-media folder, then click Scan Media.</p>
          )}

          {media && media.length > 0 && (
            <div data-testid="media-list" className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3">
              {media.map((item) => (
                <MediaCard key={item.id} item={item} isPlaying={item.id === playingId} onPlay={() => play(item.id)} />
              ))}
            </div>
          )}
        </section>

        <LiveTvSection
          list={live}
          loadError={liveError}
          refreshing={liveRefreshing}
          refreshResult={liveResult}
          refreshError={liveRefreshError}
          playingId={watchingId}
          onRefresh={handleLiveRefresh}
          onPlay={watch}
        />
      </main>
    </>
  );
}
