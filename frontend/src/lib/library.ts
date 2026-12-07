// Working with the library list on the page: grouping episodes into shows
// and seasons, "Continue Watching", "Recently Added", sorting, genres,
// "More like this" and "Pick something for me". Plain functions, no
// requests: the backend sends the whole list once (GET /api/media).

import type { Chapter, MediaItem } from "@/lib/api";

// The name to show: TMDB's title if known, else the one from the file name.
export const displayTitle = (item: MediaItem) =>
  item.media_type === "episode" ? episodeLabel(item) : (item.metadata_title ?? item.title);

export const showName = (item: MediaItem) => item.metadata_title ?? item.show_title ?? item.title;

export function episodeLabel(item: MediaItem): string {
  const code =
    item.season_number != null && item.episode_number != null
      ? `S${String(item.season_number).padStart(2, "0")}E${String(item.episode_number).padStart(2, "0")}`
      : "";
  const name = item.episode_title ?? item.title.replace(/^.* S\d+E\d+( - )?/, "");
  return [code, name].filter(Boolean).join(" · ") || item.title;
}

export const isStarted = (item: MediaItem) => !item.completed && item.position_seconds > 0;

// "Watched" = finished at least once (the server's watch history), so a film
// you start again stays watched. `completed` is only where the play head is
// now (used for resuming and "Continue Watching").
export const isWatched = (item: MediaItem) => item.times_finished > 0 || item.completed;

export type Season = { number: number; episodes: MediaItem[] };
export type Show = {
  key: string; // the show name from the files (what groups the episodes)
  name: string;
  episodes: MediaItem[]; // in order
  seasons: Season[];
  poster_path: string | null;
  year: number | null;
  genres: string[];
  rating: number | null;
  overview: string | null;
  latestAdded: string | null;
};

const byEpisode = (a: MediaItem, b: MediaItem) =>
  (a.season_number ?? 0) - (b.season_number ?? 0) || (a.episode_number ?? 0) - (b.episode_number ?? 0);

export function groupShows(items: MediaItem[]): Show[] {
  const shows = new Map<string, MediaItem[]>();
  for (const item of items) {
    if (item.media_type !== "episode" || !item.show_title) continue;
    const list = shows.get(item.show_title) ?? [];
    list.push(item);
    shows.set(item.show_title, list);
  }
  return [...shows.entries()]
    .map(([key, episodes]) => {
      episodes.sort(byEpisode);
      const seasons = new Map<number, MediaItem[]>();
      for (const episode of episodes) {
        const number = episode.season_number ?? 0;
        const season = seasons.get(number);
        if (season) season.push(episode);
        else seasons.set(number, [episode]);
      }
      const first = episodes.find((e) => e.metadata_title) ?? episodes[0];
      return {
        key,
        name: showName(first),
        episodes,
        seasons: [...seasons.entries()].sort(([a], [b]) => a - b).map(([number, list]) => ({ number, episodes: list })),
        poster_path: first.poster_path,
        year: first.year,
        genres: first.genres ?? [],
        rating: first.rating,
        overview: episodes.find((e) => e.overview)?.overview ?? null,
        latestAdded: episodes.map((e) => e.added_at ?? "").sort().at(-1) || null,
      };
    })
    .sort((a, b) => a.name.localeCompare(b.name));
}

// The episode after this one in its show (next in the season, or the first of the next season).
export function nextEpisode(item: MediaItem, items: MediaItem[]): MediaItem | null {
  if (item.media_type !== "episode" || !item.show_title) return null;
  const episodes = items.filter((i) => i.show_title === item.show_title).sort(byEpisode);
  const index = episodes.findIndex((e) => e.id === item.id);
  return index >= 0 ? (episodes[index + 1] ?? null) : null;
}

// "Continue Watching": things you started, plus the next episode of shows
// you're part-way through (the one after the last you finished), newest first.
export function continueWatching(items: MediaItem[]): MediaItem[] {
  const picks = new Map<string, { item: MediaItem; when: string }>();
  for (const item of items) {
    const when = item.progress_updated_at ?? "";
    if (isStarted(item)) {
      const key = item.show_title ? `show:${item.show_title}` : `movie:${item.id}`;
      const current = picks.get(key);
      if (!current || when > current.when) picks.set(key, { item, when });
    }
  }
  for (const show of groupShows(items)) {
    const key = `show:${show.key}`;
    const finished = show.episodes.filter((e) => e.completed);
    if (!finished.length) continue;
    const last = finished.reduce((a, b) => ((a.progress_updated_at ?? "") >= (b.progress_updated_at ?? "") ? a : b));
    // The show's episodes are already in order: no need to search the whole library.
    const next = show.episodes[show.episodes.indexOf(last) + 1] ?? null;
    const when = last.progress_updated_at ?? "";
    const current = picks.get(key);
    if (next && !next.completed && (!current || when > current.when)) picks.set(key, { item: next, when });
  }
  return [...picks.values()].sort((a, b) => b.when.localeCompare(a.when)).map((p) => p.item);
}

export function recentlyAdded(items: MediaItem[], limit = 20): MediaItem[] {
  return [...items].sort((a, b) => (b.added_at ?? "").localeCompare(a.added_at ?? "")).slice(0, limit);
}

export type SortKey = "title" | "year" | "added" | "rating";
export const SORT_LABELS: Record<SortKey, string> = {
  title: "Title (A–Z)",
  year: "Year (newest)",
  added: "Recently added",
  rating: "Rating (highest)",
};

export function sortItems<T extends { name: string; year: number | null; added: string | null; rating: number | null }>(
  list: T[],
  key: SortKey,
): T[] {
  const sorted = [...list];
  sorted.sort((a, b) => {
    if (key === "year") return (b.year ?? 0) - (a.year ?? 0) || a.name.localeCompare(b.name);
    if (key === "added") return (b.added ?? "").localeCompare(a.added ?? "");
    if (key === "rating") return (b.rating ?? 0) - (a.rating ?? 0) || a.name.localeCompare(b.name);
    return a.name.localeCompare(b.name);
  });
  return sorted;
}

export function allGenres(items: MediaItem[]): string[] {
  return [...new Set(items.flatMap((i) => i.genres ?? []))].sort();
}

// "More like this": other titles sharing genres and cast (shows count once).
export function similarTo(item: MediaItem, items: MediaItem[], limit = 12): MediaItem[] {
  const genres = new Set(item.genres ?? []);
  const cast = new Set(item.cast_names ?? []);
  const seenShows = new Set<string>([item.show_title ?? ""]);
  const scored: { item: MediaItem; score: number }[] = [];
  for (const other of items) {
    if (other.id === item.id) continue;
    if (other.show_title) {
      if (seenShows.has(other.show_title)) continue;
      seenShows.add(other.show_title);
    }
    const sharedGenres = (other.genres ?? []).filter((g) => genres.has(g)).length;
    const sharedCast = (other.cast_names ?? []).filter((c) => cast.has(c)).length;
    const score = sharedGenres * 2 + sharedCast * 3 + (other.rating ?? 0) / 10;
    if (sharedGenres || sharedCast) scored.push({ item: other, score });
  }
  return scored.sort((a, b) => b.score - a.score).slice(0, limit).map((s) => s.item);
}

export type PickFilters = {
  kind: "any" | "movie" | "show";
  genres: string[]; // any of these (empty = any genre)
  minRating: 0 | 6 | 7 | 8; // lowest TMDB score (0 = any; titles without a score then count too)
  watched: "unwatched" | "watched" | "any"; // never finished / finished before / either
  // How much time there is: "short" = under 45 minutes, "evening" = under 2 hours.
  length: "any" | "short" | "evening";
};

export const DEFAULT_PICK_FILTERS: PickFilters = { kind: "any", genres: [], minRating: 0, watched: "unwatched", length: "any" };

const MAX_MINUTES: Record<PickFilters["length"], number> = { any: Infinity, short: 45, evening: 120 };

type Candidate = { play: MediaItem; genres: string[]; rating: number | null };

// The episode to play for a show, given the watched choice (null = the show doesn't fit it).
function showPick(show: Show, watched: PickFilters["watched"]): MediaItem | null {
  const firstNew = show.episodes.find((e) => !isWatched(e));
  // Where the play head says to go on: the first episode not finished right
  // now (a rewatch in progress), else the start.
  const onward = show.episodes.find((e) => !e.completed) ?? show.episodes[0];
  if (watched === "unwatched") return firstNew ?? null;
  // "Watched before": shows you've finished every episode of.
  if (watched === "watched") return firstNew ? null : onward;
  return firstNew ?? onward;
}

// "Pick something for me": a random title matching the filters. A show counts
// once (its genres and score), and is played from its next new episode.
// `avoid` (the previous pick) is skipped when anything else matches, so
// pressing the button again gives something different.
export function pickForMe(items: MediaItem[], filters: PickFilters, avoid?: number): MediaItem | null {
  const candidates: Candidate[] = [];
  if (filters.kind !== "show") {
    for (const i of items) {
      if (i.media_type !== "movie") continue;
      if (filters.watched === "unwatched" && isWatched(i)) continue;
      if (filters.watched === "watched" && !isWatched(i)) continue;
      candidates.push({ play: i, genres: i.genres ?? [], rating: i.rating });
    }
  }
  if (filters.kind !== "movie") {
    for (const show of groupShows(items)) {
      const play = showPick(show, filters.watched);
      if (play) candidates.push({ play, genres: show.genres, rating: show.rating });
    }
  }
  const matching = candidates
    .filter(({ play, genres, rating }) => {
      if (play.duration_seconds && play.duration_seconds / 60 > MAX_MINUTES[filters.length]) return false;
      if (filters.genres.length && !genres.some((g) => filters.genres.includes(g))) return false;
      return !filters.minRating || (rating ?? 0) >= filters.minRating;
    })
    .map((c) => c.play);
  // The previous pick's title: a show counts as one title, whichever episode.
  const avoided = items.find((i) => i.id === avoid);
  const titleKey = (i: MediaItem) => (i.media_type === "episode" && i.show_title ? `s:${i.show_title}` : `m:${i.id}`);
  const others = avoided ? matching.filter((i) => titleKey(i) !== titleKey(avoided)) : matching;
  const fresh = others.length ? others : matching;
  return fresh.length ? fresh[Math.floor(Math.random() * fresh.length)] : null;
}

// "Because you watched X": the most recently finished (or watched-into) title,
// and what's similar to it that you haven't finished. Built only from this
// person's own watch history on this server.
export function becauseYouWatched(items: MediaItem[]): { source: MediaItem; picks: MediaItem[] } | null {
  const watched = items
    .filter((i) => i.progress_updated_at && (isWatched(i) || i.position_seconds > 60))
    .sort((a, b) => (b.progress_updated_at ?? "").localeCompare(a.progress_updated_at ?? ""));
  for (const source of watched.slice(0, 5)) {
    const picks = similarTo(source, items).filter((i) => !isWatched(i));
    if (picks.length) return { source, picks };
  }
  return null;
}

// "eng" -> "English"; unknown codes are shown as they are.
export function languageName(code: string | null): string {
  if (!code || code === "und") return "Unknown language";
  try {
    return new Intl.DisplayNames(["en"], { type: "language" }).of(code) ?? code;
  } catch {
    return code;
  }
}

// The chapter to skip when "Skip intro" is pressed: one named like an intro or opening.
export function introChapter(chapters: Chapter[]) {
  return chapters.find((c) => /\b(intro|opening|op|title sequence|recap)\b/i.test(c.title) && c.end) ?? null;
}
