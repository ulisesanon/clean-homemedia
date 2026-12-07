"use client";

// The app, in a living-room style. After signing in:
//   Library   Continue Watching, Recently Added, "Pick something for me"
//   Movies    all movies, sortable, filterable by genre
//   Shows     shows grouped into seasons and episodes
//   Live TV   channels with Now/Next (not on kids' profiles)
//   Party     Watch Party: watch together, in step
//   Requests  titles people asked for (not on kids' profiles)
//   People    add people and kids' profiles (administrators only)
// The tabs are icons in the bar at the top (the name shows on hover or
// keyboard focus). The search icon at the end of the bar finds titles in the
// library, and titles you don't have yet, with a "Request title" button.
//
// Playing something and then switching tab shrinks the player to the corner
// (it keeps playing) rather than stopping it. The page background follows the
// time of day (DaySky). Until there are videos or channels, sample posters
// and a sample guide fill the shelves; they don't play anything.
//
// The library updates by itself: the backend notices new files, and this
// page checks every 15 seconds whether anything changed (no Scan button).
// Live TV checks for new guide data while its tab is open.
//
// "use client" means this runs in your browser. All calls to the backend
// are in src/lib/api.ts; the library logic (shows, Continue Watching...) is
// in src/lib/library.ts.

import { Clapperboard, Film, Inbox, Library, MonitorPlay, Tv, UserCog, Users } from "lucide-react";
import { useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { AdminHome } from "@/components/AdminHome";
import { AdminSearch } from "@/components/AdminSearch";
import { AuthScreen } from "@/components/AuthScreen";
import { SplashScreen } from "@/components/SplashScreen";
import { DetailPanel } from "@/components/DetailPanel";
import { type GridEntry, LibraryGrid } from "@/components/LibraryGrid";
import { LivePlayer } from "@/components/LivePlayer";
import { LiveTvView } from "@/components/LiveTvView";
import { MediaRow, RowItem } from "@/components/MediaRow";
import { PeopleView } from "@/components/PeopleView";
import { PickForMe } from "@/components/PickForMe";
import { Player } from "@/components/Player";
import { PosterCard } from "@/components/PosterCard";
import { ProfileMenu } from "@/components/ProfileMenu";
import { RequestsView } from "@/components/RequestsView";
import { SamplePreview } from "@/components/SamplePreview";
import { ShowDetail } from "@/components/ShowDetail";
import { TaskbarSearch } from "@/components/TaskbarSearch";
import { DotLoader } from "@/components/ui/dot-loader";
import { NavBar, tabId, type NavItem } from "@/components/ui/tubelight-navbar";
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
  type MediaItem,
  type Progress,
  setHidden,
  setWatched,
  signOut,
  SIGNED_OUT_EVENT,
  type User,
} from "@/lib/api";
import {
  becauseYouWatched,
  continueWatching,
  displayTitle,
  findShow,
  groupShows,
  showAliases,
  showByKey,
  isWatched,
  nextEpisode,
  recentlyAdded,
  showName,
} from "@/lib/library";
import { orbitFrames } from "@/lib/loader-frames";
import { nextLiveChannel } from "@/lib/live-regions";
import { type SamplePoster, sampleContinue, sampleMovies, sampleShows } from "@/lib/samples";
import { plainError } from "@/lib/utils";

const progressOf = (i: MediaItem) => (i.duration_seconds ? i.position_seconds / i.duration_seconds : 0);

type View = "home" | "movies" | "shows" | "live" | "party" | "requests" | "people";
const LIBRARY_POLL_MS = 15_000;
const LIVE_TV_POLL_MS = 30_000;
// Error messages pass through plainError (no stack traces or secrets on screen).
// Titles and other catalog text are shown as they are.
const errorText = (err: unknown) => plainError(err) || "Something went wrong.";

const SPLASH_MS = 5200;

export default function Page() {
  const [auth, setAuth] = useState<{ user: User | null; needsSetup: boolean; adminSearchUnlocked: boolean } | null>(null);
  const [authError, setAuthError] = useState<string | null>(null);
  const [splashDone, setSplashDone] = useState(false);

  useEffect(() => {
    const started = Date.now();
    let splashTimer: number | undefined;
    let cancelled = false;
    const finishSplash = (immediate = false) => {
      if (cancelled) return;
      if (splashTimer !== undefined) window.clearTimeout(splashTimer);
      const wait = immediate ? 0 : Math.max(0, SPLASH_MS - (Date.now() - started));
      splashTimer = window.setTimeout(() => {
        if (!cancelled) setSplashDone(true);
      }, wait);
    };
    getAuthStatus()
      .then((status) => {
        setAuth({
          user: status.user,
          needsSetup: status.needs_setup,
          adminSearchUnlocked: status.admin_search_unlocked,
        });
        setAuthError(null);
        finishSplash(false);
      })
      .catch((err: unknown) => {
        setAuthError(errorText(err));
        finishSplash(true); // don't make phones sit on the splash after a known failure
      });
    // The backend said "sign in first" (e.g. signed out elsewhere): back to the sign-in screen.
    const onSignedOut = () => setAuth((a) => (a ? { ...a, user: null, adminSearchUnlocked: false } : a));
    window.addEventListener(SIGNED_OUT_EVENT, onSignedOut);
    return () => {
      cancelled = true;
      window.removeEventListener(SIGNED_OUT_EVENT, onSignedOut);
      if (splashTimer !== undefined) window.clearTimeout(splashTimer);
    };
  }, []);

  // Kids get a brighter, playful sky so the room looks different from adult profiles.
  useEffect(() => {
    const root = document.documentElement;
    root.dataset.profile = auth?.user?.is_kid ? "kid" : "adult";
    return () => {
      delete root.dataset.profile;
    };
  }, [auth?.user?.is_kid]);

  if (!splashDone) {
    return <SplashScreen status={authError ? "Can't reach the server…" : "Opening Fluker…"} />;
  }
  // Auth never arrived (network / CORS / backend down): show the error, don't
  // sit on the splash forever — that looked like "not loading" on phones.
  if (authError || !auth) {
    return (
      <main className="room flex min-h-screen items-center justify-center p-6 text-center text-rose-300">
        Can&apos;t reach the backend{authError ? `: ${authError}` : ""}. On a phone open this Mac&apos;s
        Wi‑Fi address on port 3000 (same Wi‑Fi, not a guest network), and keep this Mac awake.
      </main>
    );
  }
  if (!auth.user) {
    return (
      <AuthScreen
        needsSetup={auth.needsSetup}
        onSignedIn={(user) => setAuth({ user, needsSetup: false, adminSearchUnlocked: false })}
      />
    );
  }
  // Administrator gets a dashboard (analytics / people / requests), not the
  // living-room library. Everyday watching stays on family profiles.
  if (auth.user.is_admin) {
    return (
      <AdminHome
        key={auth.user.id}
        user={auth.user}
        onSignedOut={() => setAuth({ user: null, needsSetup: false, adminSearchUnlocked: false })}
        onLostAdmin={() =>
          setAuth((a) => (a?.user ? { ...a, user: { ...a.user, is_admin: false } } : a))
        }
      />
    );
  }
  return (
    <App
      key={auth.user.id}
      user={auth.user}
      adminSearchUnlocked={auth.adminSearchUnlocked}
      onAdminSearchUnlockedChange={(unlocked) => setAuth((a) => (a ? { ...a, adminSearchUnlocked: unlocked } : a))}
      onSignedOut={() => setAuth({ user: null, needsSetup: false, adminSearchUnlocked: false })}
    />
  );
}

function App({
  user,
  onSignedOut,
  adminSearchUnlocked,
  onAdminSearchUnlockedChange,
}: {
  user: User;
  onSignedOut: () => void;
  adminSearchUnlocked: boolean;
  onAdminSearchUnlockedChange: (unlocked: boolean) => void;
}) {
  const [view, setView] = useState<View>("home");
  const [health, setHealth] = useState<Health | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [media, setMedia] = useState<MediaItem[] | null>(null);
  const [mediaError, setMediaError] = useState<string | null>(null);
  const [showHidden, setShowHidden] = useState(false);
  const [libraryStatus, setLibraryStatus] = useState<LibraryStatus | null>(null);
  const [detailId, setDetailId] = useState<number | null>(null);
  const [showKey, setShowKey] = useState<string | null>(null);
  const [showSeason, setShowSeason] = useState<number | null>(null);
  const [playingId, setPlayingId] = useState<number | null>(null);
  const [busy, setBusy] = useState(false);
  const [sample, setSample] = useState<SamplePoster | null>(null);
  // The tab each player was started from: on any other tab it shrinks to the corner.
  const [playView, setPlayView] = useState<View>("home");
  const [watchView, setWatchView] = useState<View>("live");
  const [liveScroll, setLiveScroll] = useState(0);
  const [party, setParty] = useState<{ code: string; memberId: number } | null>(null);

  // Live TV (adults only).
  const [live, setLive] = useState<LiveChannelList | null>(null);
  const [liveError, setLiveError] = useState<string | null>(null);
  // Bumped after the channel playlist changes, to reload the channels at once.
  const [liveReload, setLiveReload] = useState(0);
  const [watchingId, setWatchingId] = useState<number | null>(null);
  const watching = live?.channels.find((channel) => channel.id === watchingId) ?? null;
  // Channels that failed while auto-skipping this run (cleared on a manual pick).
  const liveFailedRef = useRef<Set<number>>(new Set());
  const nextWatching = watching && live ? nextLiveChannel(live.channels, watching.id) : null;

  const items = useMemo(() => media ?? [], [media]);
  const playing = items.find((i) => i.id === playingId) ?? null;
  const detail = items.find((i) => i.id === detailId) ?? null;
  // One alias map from the whole library, so filtered lists (hidden items
  // left out) give the same show keys as the whole library.
  const aliases = useMemo(() => showAliases(items), [items]);
  const shows = useMemo(() => groupShows(items, aliases), [items, aliases]);
  const selectedShow = showByKey(shows, showKey);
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

  // On start: health and library. Then keep checking
  // whether the library changed (new files are noticed by the backend).
  useEffect(() => {
    getHealth()
      .then(setHealth)
      .catch((err: unknown) => setHealthError(errorText(err)));
    void loadMedia();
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
  }, [loadMedia]);

  useEffect(() => {
    if (user.is_kid || view !== "live") return;

    const controller = new AbortController();
    let timer: ReturnType<typeof setTimeout>;
    const poll = async () => {
      try {
        const list = await getLiveChannels(controller.signal);
        if (controller.signal.aborted) return;
        setLive(list);
        setLiveError(null);
      } catch (err) {
        if (!controller.signal.aborted) setLiveError(errorText(err));
      } finally {
        if (!controller.signal.aborted) timer = setTimeout(poll, LIVE_TV_POLL_MS);
      }
    };
    void poll();
    return () => {
      controller.abort();
      clearTimeout(timer);
    };
  }, [user.is_kid, view, liveReload]);

  // Something plays on another tab than the one it started on: it's in the corner.
  const playerDocked = (playing !== null && view !== playView) || (watching !== null && view !== watchView);

  const go = (next: View) => {
    // A detail panel or sample belongs to the tab it was opened on.
    if (next !== view) {
      setDetailId(null);
      setSample(null);
    }
    setView(next);
    window.scrollTo({ top: 0, behavior: "smooth" });
  };

  const play = useCallback((item: MediaItem) => {
    setWatchingId(null);
    setSample(null);
    setPlayingId(item.id);
    setPlayView(view);
    window.scrollTo({ top: 0, behavior: "smooth" });
  }, [view]);

  const open = useCallback((item: MediaItem) => {
    setDetailId(item.id);
    play(item);
  }, [play]);

  const handleProgressSaved = useCallback((p: Progress) => {
    setMedia(
      (list) =>
        list?.map((i) =>
          i.id === p.media_id
            ? {
                ...i,
                position_seconds: p.position_seconds,
                completed: p.completed,
                progress_updated_at: p.updated_at,
                times_finished: p.times_finished,
                last_finished_at: p.last_finished_at,
              }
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
      // By the show's key first: two shows can share a title (CodeRabbit).
      const match = (hit.show_key ? showByKey(shows, hit.show_key) : null) ?? findShow(shows, hit.show_title);
      setShowSeason(null);
      setShowKey(match?.key ?? hit.show_title);
      go("shows");
    }
  }

  function watch(channel: LiveChannel, opts?: { keepFailed?: boolean }) {
    setPlayingId(null);
    setWatchingId(channel.id);
    // An automatic skip (keepFailed) keeps the player on the tab it was
    // started from, docked if you're elsewhere (CodeRabbit). Picking a channel
    // brings it to this tab and scrolls to it, even the one already playing.
    if (!opts?.keepFailed) {
      liveFailedRef.current.clear();
      setWatchView(view);
      setLiveScroll((n) => n + 1);
    }
  }

  const skipLiveChannel = useCallback(
    (reason: "manual" | "error") => {
      if (!watching || !live) return;
      if (reason === "error") liveFailedRef.current.add(watching.id);
      const avoid = reason === "error" ? liveFailedRef.current : undefined;
      const next = nextLiveChannel(live.channels, watching.id, avoid);
      if (next) watch(next, { keepFailed: reason === "error" });
    },
    // watch closes over `view`; listing watching/live/view keeps skip correct.
    // eslint-disable-next-line react-hooks/exhaustive-deps -- watch is a plain function on each render
    [watching, live, view],
  );

  const nav: (NavItem & { view: View })[] = [
    { name: "Library", panelId: "library", icon: Library, view: "home" },
    { name: "Movies", panelId: "movies", icon: Film, view: "movies" },
    { name: "Shows", panelId: "shows", icon: Clapperboard, view: "shows" },
    ...(!user.is_kid ? [{ name: "Live TV", panelId: "live", icon: Tv, view: "live" as View }] : []),
    { name: "Party", panelId: "party", icon: Users, view: "party" },
    ...(!user.is_kid ? [{ name: "Requests", panelId: "requests", icon: Inbox, view: "requests" as View }] : []),
    ...(user.is_admin ? [{ name: "People", panelId: "people", icon: UserCog, view: "people" as View }] : []),
  ];

  const card = (i: MediaItem) => (
    <RowItem key={i.id}>
      <PosterCard
        title={i.media_type === "episode" ? showName(i) : displayTitle(i)}
        subtitle={i.media_type === "episode" ? displayTitle(i) : (i.year?.toString() ?? undefined)}
        posterPath={i.poster_path}
        progress={progressOf(i)}
        watched={isWatched(i)}
        hidden={i.hidden}
        selected={i.id === playingId}
        onClick={() => open(i)}
      />
    </RowItem>
  );

  // Prepared only when the library itself changes, not on every redraw (e.g.
  // opening a title), so the grids don't redraw thousands of posters for
  // nothing (see LibraryGrid). Measured with 5,000 titles.
  const movieEntries: GridEntry[] = useMemo(
    () =>
      visible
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
          watched: isWatched(i),
          hidden: i.hidden,
          onOpen: () => open(i),
        })),
    [visible, open],
  );
  const showEntries: GridEntry[] = useMemo(
    () =>
      groupShows(visible, aliases).map((s) => ({
        key: `s${s.key}`,
        name: s.name,
        subtitle: `${s.episodes.length} episode${s.episodes.length === 1 ? "" : "s"}`,
        year: s.year,
        added: s.latestAdded,
        rating: s.rating,
        genres: s.genres,
        posterPath: s.poster_path,
        progress: 0,
        watched: s.episodes.every(isWatched),
        hidden: s.episodes.every((e) => e.hidden),
        onOpen: () => {
          setShowSeason(null);
          setShowKey(s.key);
        },
      })),
    [visible, aliases],
  );
  // Sample posters fill a shelf only while there's nothing real for it.
  const sampleCard = (s: SamplePoster) => (
    <RowItem key={s.id} wide={s.shape === "wide"}>
      <PosterCard
        title={s.title}
        subtitle={`Sample · ${s.detail}`}
        posterPath={null}
        imageSrc={s.poster}
        wide={s.shape === "wide"}
        progress={s.progress}
        selected={sample?.id === s.id}
        testId="sample-card"
        onClick={() => {
          setDetailId(null);
          setSample(s);
          window.scrollTo({ top: 0, behavior: "smooth" });
        }}
      />
    </RowItem>
  );
  const noMovies = media !== null && !items.some((i) => i.media_type === "movie");
  const noShows = media !== null && !items.some((i) => i.media_type === "episode");
  const resume = useMemo(() => continueWatching(unhidden), [unhidden]);
  const recent = useMemo(() => recentlyAdded(unhidden, 20, aliases), [unhidden, aliases]);
  const because = useMemo(() => becauseYouWatched(unhidden), [unhidden]);

  return (
    <>
      <NavBar
        items={nav}
        activeName={nav.find((n) => n.view === view)?.name}
        onSelect={(name) => go(nav.find((n) => n.name === name)?.view ?? "home")}
        trailing={<TaskbarSearch onOpenLibraryHit={openHit} />}
      />

      <main className={`room mx-auto max-w-7xl space-y-10 px-4 pt-24 sm:px-8 ${playerDocked ? "pb-72" : "pb-16"}`}>
        <header className="flex flex-wrap items-center justify-between gap-4">
          <h1 className="font-[family-name:var(--font-display)] text-3xl font-bold tracking-tight text-white">Fluker</h1>
          {/* For screen readers and checks; the page itself shows no status panels. */}
          <p data-testid="backend-status" className="sr-only">
            {health ? `Backend reachable (${health.status})` : healthError ? `Backend unreachable: ${healthError}` : "Checking the server…"}
          </p>
          <ProfileMenu
            user={user}
            onSignedOut={onSignedOut}
            adminSearchUnlocked={adminSearchUnlocked}
            onAdminSearchLocked={() => onAdminSearchUnlockedChange(false)}
          />
        </header>

        {libraryStatus?.scanning && (
          <div className="flex items-center gap-3 text-sm text-white/60" aria-live="polite" data-testid="library-checking">
            <DotLoader frames={orbitFrames} duration={70} /> Checking for new videos…
          </div>
        )}
        {mediaError && <p className="text-rose-300">{mediaError}</p>}

        {user.is_kid && (
          <AdminSearch
            unlocked={adminSearchUnlocked}
            onUnlockedChange={onAdminSearchUnlockedChange}
            onOpenLibraryHit={openHit}
          />
        )}

        {sample && <SamplePreview sample={sample} onClose={() => setSample(null)} />}
        {watching && (
          <LivePlayer
            channel={watching}
            nextChannel={nextWatching}
            onSkipChannel={skipLiveChannel}
            docked={view !== watchView}
            scrollRequest={liveScroll}
            onExpand={() => go(watchView)}
            onClose={() => setWatchingId(null)}
          />
        )}
        {playing && (
          <Player
            item={playing}
            docked={view !== playView}
            onExpand={() => go(playView)}
            onProgressSaved={handleProgressSaved}
            nextItem={nextEpisode(playing, items)}
            onPlayNext={() => {
              const next = nextEpisode(playing, items);
              if (!next) return;
              setDetailId((current) => (current === playing.id ? next.id : current));
              // Only the episode changes: the player stays on its tab (docked
              // if you're elsewhere) instead of jumping to this one (CodeRabbit).
              setSample(null);
              setPlayingId(next.id);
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

        <TabPanel id="library" active={view === "home"}>
          {media && media.length === 0 && (
            <>
              <p className="rounded-3xl bg-surface p-8 text-center text-white/60 ring-1 ring-white/10" data-testid="empty-library">
                No videos yet. Put videos in your media folder: they appear here by themselves within seconds (on
                network drives, within a few minutes). Until then, these sample posters show how the shelves will look.
              </p>
              <MediaRow title="Continue Watching" testId="sample-continue">
                {sampleContinue.map(sampleCard)}
              </MediaRow>
              <MediaRow title="Movies" testId="sample-movies">
                {sampleMovies.map(sampleCard)}
              </MediaRow>
            </>
          )}
          {resume.length > 0 && (
            <MediaRow title="Continue Watching" testId="continue-watching">
              {resume.map(card)}
            </MediaRow>
          )}
          {recent.length > 0 && (
            <MediaRow title="Recently Added" testId="recently-added">
              {recent.map((entry) => (
                <RowItem key={entry.key}>
                  <PosterCard
                    title={entry.title}
                    subtitle={entry.subtitle}
                    posterPath={entry.posterPath}
                    onClick={() => {
                      if (entry.open === "show" && entry.showKey) {
                        setShowSeason(entry.season);
                        setShowKey(entry.showKey);
                        go("shows");
                      } else {
                        open(entry.item);
                      }
                    }}
                  />
                </RowItem>
              ))}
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
        </TabPanel>

        <TabPanel id="movies" active={view === "movies"}>
          <LibraryGrid
            title="Movies"
            entries={movieEntries}
            showHidden={showHidden}
            onShowHiddenChange={setShowHidden}
            emptyText={
              noMovies
                ? "No movies yet. Until there are, these sample posters show how this shelf will look."
                : "All your movies are hidden. Tick “Show hidden” to see them."
            }
          />
          {noMovies && (
            <MediaRow title="Sample posters" testId="sample-movies">
              {sampleMovies.map(sampleCard)}
            </MediaRow>
          )}
        </TabPanel>

        <TabPanel id="shows" active={view === "shows"}>
          {selectedShow ? (
            <ShowDetail
              key={`${selectedShow.key}:${showSeason ?? "first"}`}
              show={selectedShow}
              initialSeason={showSeason}
              onOpenEpisode={open}
              onPlay={play}
              onClose={() => {
                setShowKey(null);
                setShowSeason(null);
              }}
            />
          ) : (
            <LibraryGrid
              title="Shows"
              entries={showEntries}
              showHidden={showHidden}
              onShowHiddenChange={setShowHidden}
              emptyText="No shows yet. Episodes named like “Show Name - S01E02” (or in “Show/Season 1/” folders) appear here grouped by show."
            />
          )}
          {!selectedShow && noShows && (
            <MediaRow title="Sample posters" testId="sample-shows">
              {sampleShows.map(sampleCard)}
            </MediaRow>
          )}
        </TabPanel>

        {!user.is_kid && (
          <TabPanel id="live" active={view === "live"}>
            <LiveTvView
              list={live}
              loadError={liveError}
              playingId={watchingId}
              onPlay={watch}
              isAdmin={user.is_admin}
              onPlaylistChanged={() => setLiveReload((n) => n + 1)}
            />
          </TabPanel>
        )}

        <TabPanel id="party" active={view === "party"}>
          <WatchPartyView key={party?.code ?? "none"} library={items} started={party} />
        </TabPanel>
        {!user.is_kid && (
          <TabPanel id="requests" active={view === "requests"}>
            <RequestsView />
          </TabPanel>
        )}
        {user.is_admin && (
          <TabPanel id="people" active={view === "people"}>
            <PeopleView
              me={user}
              onLostAdmin={async () => {
                await signOut().catch(() => undefined);
                onSignedOut();
              }}
            />
          </TabPanel>
        )}

        <footer className="pt-6 text-xs text-white/60">
          <MonitorPlay size={12} className="mr-1 inline" />
          {libraryStatus?.last_scan_finished
            ? `Library checked ${new Date(libraryStatus.last_scan_finished).toLocaleTimeString()} · updates by itself`
            : "Library updates by itself"}
        </footer>
      </main>
    </>
  );
}

function TabPanel({ id, active, children }: { id: string; active: boolean; children: ReactNode }) {
  return (
    <div id={id} role="tabpanel" aria-labelledby={tabId(id)} hidden={!active} className="space-y-10">
      {active && children}
    </div>
  );
}
