"use client";

// The app, tvOS-style. After signing in:
//   Home      Continue Watching, Recently Added, "Pick something for me"
//   Movies    all movies, sortable, filterable by genre
//   Shows     shows grouped into seasons and episodes
//   Live TV   channels with Now/Next (not on kids' profiles)
//   Party     Watch Party: watch together, in step
//   Requests  titles people asked for (not on kids' profiles)
//   People    add people and kids' profiles (administrators only)
// The search bar at the top finds titles in the library, and titles you
// don't have yet, with a "Request title" button.
//
// The library updates by itself: the backend notices new files, and this
// page checks every 15 seconds whether anything changed (no Scan button).
//
// "use client" means this runs in your browser. All calls to the backend
// are in src/lib/api.ts; the library logic (shows, Continue Watching...) is
// in src/lib/library.ts.

import { Clapperboard, Film, Home, Inbox, MonitorPlay, Tv, UserCog, Users } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { AuthScreen } from "@/components/AuthScreen";
import { DetailPanel } from "@/components/DetailPanel";
import { type GridEntry, LibraryGrid } from "@/components/LibraryGrid";
import { LivePlayer } from "@/components/LivePlayer";
import { LiveTvSection } from "@/components/LiveTvSection";
import { MediaRow, RowItem } from "@/components/MediaRow";
import { PeopleView } from "@/components/PeopleView";
import { PickForMe } from "@/components/PickForMe";
import { Player } from "@/components/Player";
import { PosterCard } from "@/components/PosterCard";
import { ProfileMenu } from "@/components/ProfileMenu";
import { RequestsView } from "@/components/RequestsView";
import { SearchBar } from "@/components/SearchBar";
import { ShowDetail } from "@/components/ShowDetail";
import { StatusPill } from "@/components/StatusPill";
import { DotLoader } from "@/components/ui/dot-loader";
import { NavBar, type NavItem } from "@/components/ui/tubelight-navbar";
import { WatchPartyView } from "@/components/WatchPartyView";
import {
  createParty,
  getAuthStatus,
  getHealth,
  getLibraryStatus,
  getLiveChannels,
  getMedia,
  type Health,
  type LibraryHit,
  type LibraryStatus,
  type LiveChannel,
  type LiveChannelList,
  type LiveTvRefreshSummary,
  type MediaItem,
  type Progress,
  refreshLiveTv,
  setHidden,
  setWatched,
  SIGNED_OUT_EVENT,
  type User,
} from "@/lib/api";
import {
  becauseYouWatched,
  continueWatching,
  displayTitle,
  groupShows,
  nextEpisode,
  recentlyAdded,
  showName,
} from "@/lib/library";
import { orbitFrames } from "@/lib/loader-frames";

type View = "home" | "movies" | "shows" | "live" | "party" | "requests" | "people";
const LIBRARY_POLL_MS = 15_000;
const errorText = (err: unknown) => (err instanceof Error ? err.message : String(err));

export default function Page() {
  const [auth, setAuth] = useState<{ user: User | null; needsSetup: boolean } | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);

  useEffect(() => {
    getAuthStatus()
      .then((status) => {
        setAuth({ user: status.user, needsSetup: status.needs_setup });
        setAuthError(null);
      })
      .catch((err: unknown) => setAuthError(errorText(err)));
    // The backend said "sign in first" (e.g. signed out elsewhere): back to the sign-in screen.
    const onSignedOut = () => setAuth((a) => (a ? { ...a, user: null } : a));
    window.addEventListener(SIGNED_OUT_EVENT, onSignedOut);
    return () => window.removeEventListener(SIGNED_OUT_EVENT, onSignedOut);
  }, []);

  if (authError) {
    return (
      <main className="flex min-h-screen items-center justify-center p-6 text-center text-rose-300">
        Can&apos;t reach the backend: {authError}. Is it running? (docker compose ps)
      </main>
    );
  }
  if (!auth) return <main className="min-h-screen" aria-busy="true" />;
  if (!auth.user) {
    return <AuthScreen needsSetup={auth.needsSetup} onSignedIn={(user) => setAuth({ user, needsSetup: false })} />;
  }
  return <App key={auth.user.id} user={auth.user} onSignedOut={() => setAuth({ user: null, needsSetup: false })} />;
}

function App({ user, onSignedOut }: { user: User; onSignedOut: () => void }) {
  const [view, setView] = useState<View>("home");
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [media, setMedia] = useState<MediaItem[] | null>(null);
  const [mediaError, setMediaError] = useState<string | null>(null);
  const [showHidden, setShowHidden] = useState(false);
  const [libraryStatus, setLibraryStatus] = useState<LibraryStatus | null>(null);
  const [detailId, setDetailId] = useState<number | null>(null);
  const [showKey, setShowKey] = useState<string | null>(null);
  const [playingId, setPlayingId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [party, setParty] = useState<{ code: string; memberId: number } | null>(null);

  // Live TV (adults only).
  const [live, setLive] = useState<LiveChannelList | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  const [liveRefreshing, setLiveRefreshing] = useState(false);
  const [liveResult, setLiveResult] = useState<LiveTvRefreshSummary | null>(null);
  const [liveRefreshError, setLiveRefreshError] = useState<string | null>(null);
  const [watchingId, setWatchingId] = useState<number | null>(null);
  const watching = live?.channels.find((channel) => channel.id === watchingId) ?? null;

  const items = useMemo(() => media ?? [], [media]);
  const playing = items.find((i) => i.id === playingId) ?? null;
  const detail = items.find((i) => i.id === detailId) ?? null;
  const shows = useMemo(() => groupShows(items), [items]);
  const selectedShow = shows.find((s) => s.key === showKey) ?? null;
  const visible = useMemo(() => items.filter((i) => showHidden || !i.hidden), [items, showHidden]);
  const unhidden = useMemo(() => items.filter((i) => !i.hidden), [items]);

  const loadMedia = useCallback(async () => {
    try {
      setMedia(await getMedia(true)); // hidden ones too; filtered on the page
      setMediaError(null);
    } catch (err) {
      setMediaError(errorText(err));
    }
  }, []);

  // On start: health, library, and (for adults) Live TV. Then keep checking
  // whether the library changed (new files are noticed by the backend).
  useEffect(() => {
    getHealth()
      .then(setHealth)
      .catch((err: unknown) => setHealthError(errorText(err)));
    void loadMedia();
    if (!user.is_kid) {
      getLiveChannels()
        .then(setLive)
        .catch((err: unknown) => setLiveError(errorText(err)));
    }
    let generation: number | null = null;
    const poll = async () => {
      try {
        const status = await getLibraryStatus();
        setLibraryStatus(status);
        if (generation !== null && status.generation !== generation) await loadMedia();
        generation = status.generation;
      } catch {
        // The next check will try again.
      }
    };
    void poll();
    const timer = setInterval(poll, LIBRARY_POLL_MS);
    return () => clearInterval(timer);
  }, [loadMedia, user.is_kid]);

  const go = (next: View) => {
    setView(next);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  function play(item: MediaItem) {
    setWatchingId(null);
    setPlayingId(item.id);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function open(item: MediaItem) {
    setDetailId(item.id);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  const handleProgressSaved = useCallback((p: Progress) => {
    setMedia(
      (list) =>
        list?.map((i) =>
          i.id === p.media_id
            ? { ...i, position_seconds: p.position_seconds, completed: p.completed, progress_updated_at: p.updated_at }
            : i,
        ) ?? list,
    );
  }, []);

  async function act(action: () => Promise<unknown>) {
    setBusy(true);
    try {
      await action();
      await loadMedia();
    } catch (err) {
      setMediaError(errorText(err));
    } finally {
      setBusy(false);
    }
  }

  async function startParty(item: MediaItem) {
    try {
      const { room, member } = await createParty(item.id);
      setParty({ code: room.room_code, memberId: member.id });
      setPlayingId(null);
      setDetailId(null);
      go("party");
    } catch (err) {
      setMediaError(errorText(err));
    }
  }

  function openHit(hit: LibraryHit) {
    if (hit.kind === "movie") {
      const item = items.find((i) => i.id === hit.media_id);
      if (item) open(item);
    } else {
      setShowKey(hit.show_title);
      go("shows");
    }
  }

  async function handleLiveRefresh() {
    setLiveRefreshing(true);
    setLiveRefreshError(null);
    setLiveResult(null);
    try {
      setLiveResult(await refreshLiveTv());
      setLive(await getLiveChannels());
    } catch (err) {
      setLiveRefreshError(errorText(err));
    } finally {
      setLiveRefreshing(false);
    }
  }

  function watch(channel: LiveChannel) {
    setPlayingId(null);
    setWatchingId(channel.id);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  const nav: (NavItem & { view: View })[] = [
    { name: "Home", url: "#home", icon: Home, view: "home" },
    { name: "Movies", url: "#movies", icon: Film, view: "movies" },
    { name: "Shows", url: "#shows", icon: Clapperboard, view: "shows" },
    ...(!user.is_kid ? [{ name: "Live TV", url: "#live", icon: Tv, view: "live" as View }] : []),
    { name: "Party", url: "#party", icon: Users, view: "party" },
    ...(!user.is_kid ? [{ name: "Requests", url: "#requests", icon: Inbox, view: "requests" as View }] : []),
    ...(user.is_admin ? [{ name: "People", url: "#people", icon: UserCog, view: "people" as View }] : []),
  ];

  const progressOf = (i: MediaItem) => (i.duration_seconds ? i.position_seconds / i.duration_seconds : 0);
  const card = (i: MediaItem) => (
    <RowItem key={i.id}>
      <PosterCard
        title={i.media_type === "episode" ? showName(i) : displayTitle(i)}
        subtitle={i.media_type === "episode" ? displayTitle(i) : (i.year?.toString() ?? undefined)}
        posterPath={i.poster_path}
        progress={progressOf(i)}
        watched={i.completed}
        hidden={i.hidden}
        selected={i.id === playingId}
        onClick={() => open(i)}
      />
    </RowItem>
  );

  const movieEntries: GridEntry[] = visible
    .filter((i) => i.media_type === "movie")
    .map((i) => ({
      key: `m${i.id}`,
      name: displayTitle(i),
      subtitle: i.year?.toString(),
      year: i.year,
      added: i.added_at,
      rating: i.rating,
      genres: i.genres ?? [],
      posterPath: i.poster_path,
      progress: progressOf(i),
      watched: i.completed,
      hidden: i.hidden,
      onOpen: () => open(i),
    }));
  const showEntries: GridEntry[] = groupShows(visible).map((s) => ({
    key: `s${s.key}`,
    name: s.name,
    subtitle: `${s.episodes.length} episode${s.episodes.length === 1 ? "" : "s"}`,
    year: s.year,
    added: s.latestAdded,
    rating: s.rating,
    genres: s.genres,
    posterPath: s.poster_path,
    progress: 0,
    watched: s.episodes.every((e) => e.completed),
    hidden: s.episodes.every((e) => e.hidden),
    onOpen: () => setShowKey(s.key),
  }));
  const resume = continueWatching(unhidden);
  const recent = recentlyAdded(unhidden);
  const because = becauseYouWatched(unhidden);

  return (
    <>
      <NavBar
        items={nav}
        active={nav.find((n) => n.view === view)?.name}
        onSelect={(name) => go(nav.find((n) => n.name === name)?.view ?? "home")}
      />

      <main className="mx-auto max-w-7xl space-y-10 px-4 pt-24 pb-16 sm:px-8">
        <header className="flex flex-wrap items-center justify-between gap-4">
          <h1 className="text-3xl font-bold tracking-tight text-white">Media Server</h1>
          <SearchBar onOpenLibraryHit={openHit} />
          <div className="flex items-center gap-3">
            <StatusPill health={health} error={healthError} />
            <ProfileMenu user={user} onSignedOut={onSignedOut} />
          </div>
        </header>

        {libraryStatus?.scanning && (
          <p className="flex items-center gap-3 text-sm text-white/50" aria-live="polite" data-testid="library-checking">
            <DotLoader frames={orbitFrames} duration={70} /> Checking for new videos…
          </p>
        )}
        {mediaError && <p className="text-rose-300">{mediaError}</p>}

        {watching && <LivePlayer channel={watching} onClose={() => setWatchingId(null)} />}
        {playing && (
          <Player
            item={playing}
            onProgressSaved={handleProgressSaved}
            nextItem={nextEpisode(playing, items)}
            onPlayNext={() => {
              const next = nextEpisode(playing, items);
              if (next) setPlayingId(next.id);
            }}
            onClose={() => setPlayingId(null)}
          />
        )}
        {detail && (
          <DetailPanel
            item={detail}
            library={unhidden}
            busy={busy}
            onPlay={play}
            onWatched={(i, watched) => act(() => setWatched(i.id, watched))}
            onHidden={(i, hidden) => act(() => setHidden(i.id, hidden))}
            onParty={startParty}
            onOpen={open}
            onClose={() => setDetailId(null)}
          />
        )}

        {view === "home" && (
          <>
            {media && media.length === 0 && (
              <p className="rounded-3xl bg-surface p-8 text-center text-white/60 ring-1 ring-white/10" data-testid="empty-library">
                No videos yet. Put videos in your media folder: they appear here by themselves within seconds (on network
                drives, within a few minutes).
              </p>
            )}
            {resume.length > 0 && (
              <MediaRow title="Continue Watching" testId="continue-watching">
                {resume.map(card)}
              </MediaRow>
            )}
            {recent.length > 0 && (
              <MediaRow title="Recently Added" testId="recently-added">
                {recent.map(card)}
              </MediaRow>
            )}
            {because && (
              <MediaRow
                title={`Because you watched ${because.source.media_type === "episode" ? showName(because.source) : displayTitle(because.source)}`}
                testId="because-you-watched"
              >
                {because.picks.map(card)}
              </MediaRow>
            )}
            {items.length > 0 && <PickForMe items={unhidden} onOpen={open} onPlay={play} />}
          </>
        )}

        {view === "movies" && (
          <LibraryGrid
            title="Movies"
            entries={movieEntries}
            showHidden={showHidden}
            onShowHiddenChange={setShowHidden}
            emptyText="No movies yet."
          />
        )}

        {view === "shows" &&
          (selectedShow ? (
            <ShowDetail show={selectedShow} onOpenEpisode={open} onPlay={play} onClose={() => setShowKey(null)} />
          ) : (
            <LibraryGrid
              title="Shows"
              entries={showEntries}
              showHidden={showHidden}
              onShowHiddenChange={setShowHidden}
              emptyText="No shows yet. Episodes named like “Show Name - S01E02” (or in “Show/Season 1/” folders) appear here grouped by show."
            />
          ))}

        {view === "live" && !user.is_kid && (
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
        )}

        {view === "party" && <WatchPartyView key={party?.code ?? "none"} library={items} started={party} />}
        {view === "requests" && !user.is_kid && <RequestsView />}
        {view === "people" && user.is_admin && <PeopleView me={user} />}

        <footer className="pt-6 text-xs text-white/30">
          <MonitorPlay size={12} className="mr-1 inline" />
          {libraryStatus?.last_scan_finished
            ? `Library checked ${new Date(libraryStatus.last_scan_finished).toLocaleTimeString()} · updates by itself`
            : "Library updates by itself"}
        </footer>
      </main>
    </>
  );
}
