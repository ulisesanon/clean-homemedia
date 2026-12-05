"use client";

// "Pick something for me": choose movie or show, any number of genres, a
// lowest TMDB score, how much time there is, and whether it should be new to
// you, something you've seen, or either; get a random match (shows start at
// their next new episode). Pressing again picks something different.

import { Dices, Play, Star } from "lucide-react";
import { useState } from "react";
import type { MediaItem } from "@/lib/api";
import { allGenres, DEFAULT_PICK_FILTERS, displayTitle, isWatched, type PickFilters, pickForMe, showName } from "@/lib/library";

type Props = { items: MediaItem[]; onOpen: (item: MediaItem) => void; onPlay: (item: MediaItem) => void };

export function PickForMe({ items, onOpen, onPlay }: Props) {
  const [filters, setFilters] = useState<PickFilters>(DEFAULT_PICK_FILTERS);
  const [pick, setPick] = useState<MediaItem | null | undefined>(undefined);
  const genres = allGenres(items);
  const select = "rounded-full bg-black/30 px-3 py-1.5 text-sm text-white ring-1 ring-white/10";
  const change = (next: Partial<PickFilters>) => setFilters({ ...filters, ...next });
  const toggleGenre = (genre: string) =>
    change({ genres: filters.genres.includes(genre) ? filters.genres.filter((g) => g !== genre) : [...filters.genres, genre] });

  return (
    <section data-testid="pick-for-me" aria-label="Pick something for me" className="space-y-3 rounded-3xl bg-gradient-to-br from-indigo-500/20 to-fuchsia-500/10 p-5 ring-1 ring-white/10">
      <h2 className="flex items-center gap-2 text-xl font-bold text-white">
        <Dices size={20} /> Can&apos;t decide?
      </h2>
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Movie or show" className={select} value={filters.kind} onChange={(e) => change({ kind: e.target.value as PickFilters["kind"] })}>
          <option value="any">Movie or show</option>
          <option value="movie">A movie</option>
          <option value="show">A show</option>
        </select>
        <select aria-label="Seen before" className={select} value={filters.watched} onChange={(e) => change({ watched: e.target.value as PickFilters["watched"] })}>
          <option value="unwatched">Something new to me</option>
          <option value="watched">Something I&apos;ve seen</option>
          <option value="any">New or seen</option>
        </select>
        <select aria-label="Lowest TMDB score" className={select} value={filters.minRating} onChange={(e) => change({ minRating: Number(e.target.value) as PickFilters["minRating"] })}>
          <option value={0}>Any score</option>
          <option value={6}>Score 6+</option>
          <option value={7}>Score 7+</option>
          <option value={8}>Score 8+</option>
        </select>
        <select aria-label="How much time" className={select} value={filters.length} onChange={(e) => change({ length: e.target.value as PickFilters["length"] })}>
          <option value="any">Any length</option>
          <option value="short">Under 45 minutes</option>
          <option value="evening">Under 2 hours</option>
        </select>
        <button type="button" data-testid="pick-button" onClick={() => setPick(pickForMe(items, filters, pick?.id))} className="rounded-full bg-white px-4 py-1.5 text-sm font-semibold text-black">
          {pick ? "Pick again" : "Pick something for me"}
        </button>
      </div>
      {genres.length > 0 && (
        <div role="group" aria-label="Genres (any of them)" className="flex flex-wrap items-center gap-1.5">
          <span className="mr-1 text-sm text-white/60">Genres:</span>
          {genres.map((g) => {
            const on = filters.genres.includes(g);
            return (
              <button
                key={g}
                type="button"
                aria-pressed={on}
                onClick={() => toggleGenre(g)}
                className={`rounded-full px-2.5 py-1 text-xs ring-1 ${on ? "bg-white text-black ring-white" : "bg-black/20 text-white/80 ring-white/10"}`}
              >
                {g}
              </button>
            );
          })}
          {filters.genres.length > 0 && (
            <button type="button" onClick={() => change({ genres: [] })} className="px-2 text-xs text-white/60 underline-offset-2 hover:underline">
              Any genre
            </button>
          )}
        </div>
      )}
      {pick === null && <p className="text-sm text-white/60">Nothing matches those choices. Try fewer filters.</p>}
      {pick && (
        <div className="flex flex-wrap items-center gap-3" data-testid="pick-result">
          <button type="button" onClick={() => onOpen(pick)} className="text-left text-lg font-semibold text-white underline-offset-4 hover:underline">
            {pick.media_type === "episode" ? `${showName(pick)} · ${displayTitle(pick)}` : displayTitle(pick)}
          </button>
          {pick.rating != null && pick.rating > 0 && (
            <span className="flex items-center gap-1 text-sm text-white/60">
              <Star size={14} /> {pick.rating.toFixed(1)}
            </span>
          )}
          {isWatched(pick) && (
            <span className="text-sm text-white/60">
              Seen {pick.times_finished > 1 ? `${pick.times_finished} times` : "before"}
            </span>
          )}
          <button type="button" onClick={() => onPlay(pick)} className="flex items-center gap-1 rounded-full bg-white/10 px-3 py-1 text-sm text-white">
            <Play size={14} /> Play
          </button>
        </div>
      )}
    </section>
  );
}
