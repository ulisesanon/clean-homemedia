import { describe, expect, it } from "vitest";
import type { MediaItem } from "@/lib/api";
import {
  allGenres,
  becauseYouWatched,
  continueWatching,
  displayTitle,
  episodeLabel,
  groupShows,
  introChapter,
  nextEpisode,
  pickForMe,
  recentlyAdded,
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
    file_path: `title-${id}.mp4`,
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
    chapters: null,
    subtitle_tracks: null,
    audio_tracks: null,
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
    expect(aShow.key).toBe("A Show");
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
    expect(recentlyAdded([old, newest, newer], 2).map((i) => i.id)).toEqual([newest.id, newer.id]);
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

describe("pickForMe", () => {
  const shortFilm = item({ duration_seconds: 30 * 60, genres: ["Comedy"] });
  const longFilm = item({ duration_seconds: 150 * 60, genres: ["Drama"] });
  const seen = item({ duration_seconds: 30 * 60, completed: true, genres: ["Comedy"] });
  const e1 = episode("Show", 1, 1, { completed: true, duration_seconds: 25 * 60 });
  const e2 = episode("Show", 1, 2, { duration_seconds: 25 * 60, genres: ["Comedy"] });
  const all = [shortFilm, longFilm, seen, e1, e2];

  it("respects the time available and the genre", () => {
    expect(pickForMe(all, { kind: "movie", genre: "", unwatchedOnly: true, length: "short" })?.id).toBe(shortFilm.id);
    expect(pickForMe(all, { kind: "movie", genre: "Drama", unwatchedOnly: false, length: "evening" })).toBeNull();
    expect(pickForMe(all, { kind: "movie", genre: "Drama", unwatchedOnly: false, length: "any" })?.id).toBe(longFilm.id);
  });
  it("plays a show from its next unwatched episode", () => {
    expect(pickForMe(all, { kind: "show", genre: "", unwatchedOnly: true, length: "any" })?.id).toBe(e2.id);
  });
  it("returns null when nothing fits", () => {
    expect(pickForMe([seen], { kind: "any", genre: "", unwatchedOnly: true, length: "any" })).toBeNull();
  });
});

describe("introChapter", () => {
  it("finds a chapter named like an intro", () => {
    const chapters = [
      { title: "Recap", start: 0, end: 30 },
      { title: "Opening Credits", start: 30, end: 90 },
      { title: "Part 1", start: 90, end: null },
    ];
    expect(introChapter(item({ chapters }))?.title).toBe("Recap");
    expect(introChapter(item({ chapters: [{ title: "Part 1", start: 0, end: null }] }))).toBeNull();
    expect(introChapter(item())).toBeNull();
  });
});
