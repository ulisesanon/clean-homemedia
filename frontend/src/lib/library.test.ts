import { describe, expect, it } from "vitest";
import type { MediaItem } from "@/lib/api";
import {
  allGenres,
  becauseYouWatched,
  continueWatching,
  displayTitle,
  episodeLabel,
  groupShows,
  infoBarText,
  introChapter,
  isWatched,
  nextEpisode,
  DEFAULT_PICK_FILTERS,
  type PickFilters,
  pickForMe,
  recentlyAdded,
  showByKey,
  similarTo,
  sortItems,
} from "@/lib/library";

let nextId = 1;

// A catalog entry with sensible defaults; pass only what the test cares about.
function item(fields: Partial<MediaItem> = {}): MediaItem {
  const id = fields.id ?? nextId++;
  return {
    id,
    title: `Title ${id}`,
    file_extension: "mp4",
    container_format: "mp4",
    duration_seconds: 5400,
    video_codec: "h264",
    audio_codec: "aac",
    width: 1920,
    height: 1080,
    file_size_bytes: 1,
    added_at: "2026-01-01T00:00:00Z",
    media_type: "movie",
    show_title: null,
    season_number: null,
    episode_number: null,
    year: 2020,
    tmdb_id: null,
    tmdb_type: null,
    metadata_title: null,
    episode_title: null,
    overview: null,
    poster_path: null,
    backdrop_path: null,
    genres: null,
    cast_names: null,
    rating: null,
    certification: null,
    trailer_key: null,
    position_seconds: 0,
    completed: false,
    progress_updated_at: null,
    times_finished: 0,
    last_finished_at: null,
    hidden: false,
    ...fields,
  };
}

function episode(show: string, season: number, number: number, fields: Partial<MediaItem> = {}): MediaItem {
  return item({
    media_type: "episode",
    show_title: show,
    season_number: season,
    episode_number: number,
    title: `${show} S${String(season).padStart(2, "0")}E${String(number).padStart(2, "0")}`,
    ...fields,
  });
}

describe("titles", () => {
  it("prefers TMDB's title for movies", () => {
    expect(displayTitle(item({ title: "the matrix 1999", metadata_title: "The Matrix" }))).toBe("The Matrix");
    expect(displayTitle(item({ title: "Home video" }))).toBe("Home video");
  });
  it("labels episodes with their code and name", () => {
    expect(episodeLabel(episode("Show", 1, 2, { episode_title: "Pilot" }))).toBe("S01E02 · Pilot");
    expect(episodeLabel(episode("Show", 1, 2, { title: "Show S01E02 - From file" }))).toBe("S01E02 · From file");
    expect(episodeLabel(episode("Show", 1, 2))).toBe("S01E02");
  });
});

describe("infoBarText", () => {
  it("names the show and the episode", () => {
    expect(infoBarText(episode("Show", 1, 2, { episode_title: "Pilot", metadata_title: "The Show" }))).toEqual({
      title: "The Show",
      details: "S1 E2 · Pilot",
    });
    expect(infoBarText(episode("Show", 1, 2, { title: "Show S01E02 - From file" })).details).toBe("S1 E2 · From file");
    expect(infoBarText(episode("Show", 1, 2)).details).toBe("S1 E2");
  });
  it("gives a film's year, age rating and length", () => {
    expect(infoBarText(item({ metadata_title: "Film", year: 2023, certification: "PG-13", duration_seconds: 6720 }))).toEqual({
      title: "Film",
      details: "2023 · PG-13 · 1 h 52 min",
    });
    expect(infoBarText(item({ title: "Home video", year: null, duration_seconds: 300 })).details).toBe("5 min");
    expect(infoBarText(item({ year: null, duration_seconds: null })).details).toBe("");
  });
});

describe("groupShows", () => {
  it("groups episodes into shows and seasons, in order", () => {
    const items = [
      episode("B Show", 2, 1),
      episode("A Show", 1, 2, { added_at: "2026-03-01T00:00:00Z" }),
      episode("A Show", 1, 1, { metadata_title: "A Show (TMDB)", poster_path: "/a.jpg" }),
      episode("A Show", 2, 1),
      item({ title: "A movie" }),
    ];
    const shows = groupShows(items);
    expect(shows.map((s) => s.name)).toEqual(["A Show (TMDB)", "B Show"]);
    const aShow = shows[0];
    expect(aShow.key).toBe("name:a show");
    expect(aShow.episodes.map((e) => [e.season_number, e.episode_number])).toEqual([
      [1, 1],
      [1, 2],
      [2, 1],
    ]);
    expect(aShow.seasons.map((s) => s.number)).toEqual([1, 2]);
    expect(aShow.poster_path).toBe("/a.jpg");
    expect(aShow.latestAdded).toBe("2026-03-01T00:00:00Z");
  });
});

describe("nextEpisode", () => {
  it("finds the next in the season, then the first of the next season", () => {
    const s1e1 = episode("Show", 1, 1);
    const s1e2 = episode("Show", 1, 2);
    const s2e1 = episode("Show", 2, 1);
    const items = [s2e1, s1e2, s1e1, item()];
    expect(nextEpisode(s1e1, items)?.id).toBe(s1e2.id);
    expect(nextEpisode(s1e2, items)?.id).toBe(s2e1.id);
    expect(nextEpisode(s2e1, items)).toBeNull();
    expect(nextEpisode(item(), items)).toBeNull();
  });
});

describe("continueWatching", () => {
  it("lists started titles newest first and the next episode of a show in progress", () => {
    const started = item({ position_seconds: 600, progress_updated_at: "2026-02-01T00:00:00Z" });
    const finished = item({ completed: true, position_seconds: 5400, progress_updated_at: "2026-02-05T00:00:00Z" });
    const e1 = episode("Show", 1, 1, { completed: true, progress_updated_at: "2026-02-03T00:00:00Z" });
    const e2 = episode("Show", 1, 2);
    const picks = continueWatching([started, finished, e1, e2]);
    expect(picks.map((p) => p.id)).toEqual([e2.id, started.id]);
  });
  it("shows the half-watched episode rather than the next one", () => {
    const e1 = episode("Show", 1, 1, { completed: true, progress_updated_at: "2026-02-03T00:00:00Z" });
    const e2 = episode("Show", 1, 2, { position_seconds: 100, progress_updated_at: "2026-02-04T00:00:00Z" });
    const e3 = episode("Show", 1, 3);
    expect(continueWatching([e1, e2, e3]).map((p) => p.id)).toEqual([e2.id]);
  });
});

describe("sorting and filtering", () => {
  it("recentlyAdded puts the newest first and respects the limit", () => {
    const old = item({ added_at: "2025-01-01T00:00:00Z" });
    const newer = item({ added_at: "2026-01-01T00:00:00Z" });
    const newest = item({ added_at: "2026-06-01T00:00:00Z" });
    expect(recentlyAdded([old, newest, newer], 2).map((i) => i.item.id)).toEqual([newest.id, newer.id]);
  });
  it("sortItems sorts by each key with the title as tie-breaker", () => {
    const list = [
      { name: "B", year: 2020, added: "2026-01-02", rating: 7 },
      { name: "A", year: 2020, added: "2026-01-01", rating: 9 },
      { name: "C", year: 2022, added: "2026-01-03", rating: null },
    ];
    expect(sortItems(list, "title").map((i) => i.name)).toEqual(["A", "B", "C"]);
    expect(sortItems(list, "year").map((i) => i.name)).toEqual(["C", "A", "B"]);
    expect(sortItems(list, "added").map((i) => i.name)).toEqual(["C", "B", "A"]);
    expect(sortItems(list, "rating").map((i) => i.name)).toEqual(["A", "B", "C"]);
    expect(list.map((i) => i.name)).toEqual(["B", "A", "C"]); // the original is untouched
  });
  it("allGenres lists each genre once, sorted", () => {
    expect(allGenres([item({ genres: ["Drama", "Action"] }), item({ genres: ["Action"] }), item()])).toEqual([
      "Action",
      "Drama",
    ]);
  });
});

describe("recommendations", () => {
  it("similarTo ranks shared cast above shared genres and counts a show once", () => {
    const source = item({ genres: ["Drama"], cast_names: ["Ann"] });
    const sameCast = item({ genres: [], cast_names: ["Ann"] });
    const sameGenre = item({ genres: ["Drama"], cast_names: [] });
    const e1 = episode("Show", 1, 1, { genres: ["Drama"] });
    const e2 = episode("Show", 1, 2, { genres: ["Drama"] });
    const unrelated = item({ genres: ["Comedy"] });
    const picks = similarTo(source, [source, unrelated, e2, e1, sameGenre, sameCast]);
    expect(picks[0].id).toBe(sameCast.id);
    expect(picks.filter((p) => p.show_title === "Show")).toHaveLength(1);
    expect(picks.map((p) => p.id)).not.toContain(unrelated.id);
    expect(picks.map((p) => p.id)).not.toContain(source.id);
  });
  it("becauseYouWatched starts from the most recently watched title with matches", () => {
    const watched = item({ genres: ["Drama"], completed: true, progress_updated_at: "2026-02-01T00:00:00Z" });
    const pick = item({ genres: ["Drama"] });
    const alreadySeen = item({ genres: ["Drama"], completed: true, progress_updated_at: "2026-01-01T00:00:00Z" });
    const result = becauseYouWatched([watched, pick, alreadySeen]);
    expect(result?.source.id).toBe(watched.id);
    expect(result?.picks.map((p) => p.id)).toEqual([pick.id]);
    expect(becauseYouWatched([item(), item()])).toBeNull();
  });
});

describe("isWatched", () => {
  it("counts a title finished before as watched even while it's started again", () => {
    expect(isWatched(item())).toBe(false);
    expect(isWatched(item({ completed: true }))).toBe(true);
    expect(isWatched(item({ times_finished: 1, completed: false, position_seconds: 30 }))).toBe(true);
  });
});

describe("pickForMe", () => {
  const shortFilm = item({ duration_seconds: 30 * 60, genres: ["Comedy"], rating: 6.5 });
  const longFilm = item({ duration_seconds: 150 * 60, genres: ["Drama"], rating: 8.2 });
  const seen = item({ duration_seconds: 30 * 60, times_finished: 2, genres: ["Comedy"], rating: 7.1 });
  // A film finished before and started again: still "seen".
  const rewatching = item({ duration_seconds: 90 * 60, times_finished: 1, position_seconds: 600, genres: ["Horror"] });
  const e1 = episode("Show", 1, 1, { completed: true, times_finished: 1, duration_seconds: 25 * 60, genres: ["Animation"], rating: 7.5 });
  const e2 = episode("Show", 1, 2, { duration_seconds: 25 * 60, genres: ["Animation"], rating: 7.5 });
  const all = [shortFilm, longFilm, seen, rewatching, e1, e2];
  const pick = (f: Partial<PickFilters>, items = all, avoid?: number) => pickForMe(items, { ...DEFAULT_PICK_FILTERS, ...f }, avoid);
  // Every possible pick for these filters (the choice is random).
  const options = (f: Partial<PickFilters>, items = all) => {
    const ids = new Set<number>();
    for (let n = 0; n < 200; n++) {
      const p = pick(f, items);
      if (p) ids.add(p.id);
    }
    return [...ids].sort((a, b) => a - b);
  };

  it("respects the time available", () => {
    expect(options({ kind: "movie", length: "short" })).toEqual([shortFilm.id]);
    expect(options({ kind: "movie", length: "evening", genres: ["Drama"], watched: "any" })).toEqual([]);
    expect(options({ kind: "movie", length: "any", genres: ["Drama"] })).toEqual([longFilm.id]);
  });
  it("matches any of several genres", () => {
    expect(options({ genres: ["Comedy", "Animation"] })).toEqual([shortFilm.id, e2.id]);
    expect(options({ genres: ["Comedy", "Drama"], watched: "any", kind: "movie" })).toEqual([shortFilm.id, longFilm.id, seen.id]);
  });
  it("keeps to the lowest TMDB score, leaving out titles without one", () => {
    expect(options({ minRating: 7 })).toEqual([longFilm.id, e2.id]);
    expect(options({ minRating: 8 })).toEqual([longFilm.id]);
    expect(options({ minRating: 6, kind: "movie", watched: "watched" })).toEqual([seen.id]); // rewatching has no score
    expect(options({ minRating: 0, kind: "movie", watched: "watched" })).toEqual([seen.id, rewatching.id]);
  });
  it("chooses new, seen before, or either, using the watch history", () => {
    expect(options({ kind: "movie", watched: "unwatched" })).toEqual([shortFilm.id, longFilm.id]);
    expect(options({ kind: "movie", watched: "watched" })).toEqual([seen.id, rewatching.id]);
    expect(options({ kind: "movie", watched: "any" })).toEqual([shortFilm.id, longFilm.id, seen.id, rewatching.id]);
  });
  it("plays a show from its next new episode, and counts a show as seen once every episode is", () => {
    expect(options({ kind: "show" })).toEqual([e2.id]);
    expect(options({ kind: "show", watched: "watched" })).toEqual([]);
    const done2 = { ...e2, times_finished: 1, completed: true };
    expect(options({ kind: "show", watched: "watched" }, [e1, done2])).toEqual([e1.id]); // rewatch from the start
    expect(options({ kind: "show", watched: "unwatched" }, [e1, done2])).toEqual([]);
    // A rewatch in progress goes on from where the play head is.
    const rewatchingE1 = { ...e1, completed: false, position_seconds: 100 };
    expect(options({ kind: "show", watched: "watched" }, [rewatchingE1, done2])).toEqual([e1.id]);
    expect(options({ kind: "show", watched: "watched" }, [{ ...e1 }, { ...done2, completed: false }])).toEqual([e2.id]);
  });
  it("picks something different next time when it can", () => {
    for (let n = 0; n < 50; n++) expect(pick({ kind: "movie" }, all, shortFilm.id)?.id).toBe(longFilm.id);
    expect(pick({ kind: "movie", length: "short" }, all, shortFilm.id)?.id).toBe(shortFilm.id); // the only match
  });
  it("doesn't pick the same show again, even at a different episode", () => {
    const e3 = episode("Show", 1, 3, { duration_seconds: 25 * 60, genres: ["Animation"], rating: 7.5 });
    // Last time it picked episode 2; since then episode 2 was finished, so the show would now start at episode 3.
    const later = [shortFilm, e1, { ...e2, completed: true, times_finished: 1 }, e3];
    for (let n = 0; n < 50; n++) expect(pick({ length: "short" }, later, e2.id)?.id).toBe(shortFilm.id);
    expect(pick({ kind: "show" }, later, e2.id)?.id).toBe(e3.id); // the only match
  });
  it("returns null when nothing fits", () => {
    expect(pick({ watched: "unwatched" }, [seen])).toBeNull();
  });
});

describe("introChapter", () => {
  it("finds a chapter named like an intro", () => {
    const chapters = [
      { title: "Recap", start: 0, end: 30 },
      { title: "Opening Credits", start: 30, end: 90 },
      { title: "Part 1", start: 90, end: null },
    ];
    expect(introChapter(chapters)?.title).toBe("Recap");
    expect(introChapter([{ title: "Part 1", start: 0, end: null }])).toBeNull();
    expect(introChapter([])).toBeNull();
  });

  it("treats a short opening timestamp chapter as the intro", () => {
    const chapters = [
      { title: "00:00:00.000", start: 0, end: 38.5 },
      { title: "00:00:38.500", start: 38.5, end: 1200 },
    ];
    expect(introChapter(chapters)?.end).toBe(38.5);
    expect(introChapter([{ title: "00:00:00.000", start: 0, end: 5 }])).toBeNull();
    expect(introChapter([{ title: "00:00:00.000", start: 0, end: 400 }])).toBeNull();
  });
});

describe("review fixes (PR #32)", () => {
  it("orders two copies of one episode by id, like the Watch Party server", () => {
    const e1 = episode("Show", 1, 1);
    const later = episode("Show", 1, 2);
    const earlier = { ...episode("Show", 1, 2), id: later.id - 100 };
    expect(nextEpisode(e1, [e1, later, earlier])?.id).toBe(earlier.id);
  });

  it("only follows a stale name key to a show when one show has that name", () => {
    const matched = episode("Show", 1, 1, { tmdb_id: 9, tmdb_type: "tv" });
    const other = episode("Show", 1, 1, { tmdb_id: 10, tmdb_type: "tv" });
    expect(showByKey(groupShows([matched]), "name:show")?.key).toBe("tmdb:9");
    expect(showByKey(groupShows([matched, other]), "name:show")).toBeNull();
  });

  it("keeps an unmatched episode in its matched show", () => {
    const e1 = item({ media_type: "episode", show_title: "Show", season_number: 1, episode_number: 1, tmdb_id: 9, tmdb_type: "tv" });
    const e2 = item({ media_type: "episode", show_title: "show ", season_number: 1, episode_number: 2 });
    expect(groupShows([e1, e2])).toHaveLength(1);
    expect(nextEpisode(e1, [e1, e2])?.id).toBe(e2.id);
  });

  it("keeps shows apart when a name belongs to two TMDB shows", () => {
    const us = item({ media_type: "episode", show_title: "The Office", season_number: 1, episode_number: 1, tmdb_id: 1, tmdb_type: "tv" });
    const uk = item({ media_type: "episode", show_title: "The Office", season_number: 1, episode_number: 1, tmdb_id: 2, tmdb_type: "tv" });
    const loose = item({ media_type: "episode", show_title: "The Office", season_number: 1, episode_number: 2 });
    expect(groupShows([us, uk, loose])).toHaveLength(3);
  });

  it("never skips a named first chapter as the intro", () => {
    expect(introChapter([{ title: "Part 1", start: 0, end: 90 }, { title: "Part 2", start: 90, end: 900 }])).toBeNull();
  });
});
