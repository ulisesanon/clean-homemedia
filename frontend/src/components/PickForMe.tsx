"use client";

// "Pick something for me": choose movie or show, a genre, and whether it
// must be unwatched; get a random match (shows start at their next episode).

import { Dices, Play } from "lucide-react";
import { useState } from "react";
import type { MediaItem } from "@/lib/api";
import { allGenres, displayTitle, type PickFilters, pickForMe, showName } from "@/lib/library";

type Props = { items: MediaItem[]; onOpen: (item: MediaItem) => void; onPlay: (item: MediaItem) => void };

export function PickForMe({ items, onOpen, onPlay }: Props) {
  const [filters, setFilters] = useState<PickFilters>({ kind: "any", genre: "", unwatchedOnly: true, length: "any" });
  const [pick, setPick] = useState<MediaItem | null | undefined>(undefined);
  const genres = allGenres(items);
  const select = "rounded-full bg-black/30 px-3 py-1.5 text-sm text-white ring-1 ring-white/10";

  return (
    <section data-testid="pick-for-me" aria-label="Pick something for me" className="space-y-3 rounded-3xl bg-gradient-to-br from-indigo-500/20 to-fuchsia-500/10 p-5 ring-1 ring-white/10">
      <h2 className="flex items-center gap-2 text-xl font-bold text-white">
        <Dices size={20} /> Can&apos;t decide?
      </h2>
      <div className="flex flex-wrap items-center gap-2">
        <select aria-label="Movie or show" className={select} value={filters.kind} onChange={(e) => setFilters({ ...filters, kind: e.target.value as PickFilters["kind"] })}>
          <option value="any">Movie or show</option>
          <option value="movie">A movie</option>
          <option value="show">A show</option>
        </select>
        {genres.length > 0 && (
          <select aria-label="Genre" className={select} value={filters.genre} onChange={(e) => setFilters({ ...filters, genre: e.target.value })}>
            <option value="">Any genre</option>
            {genres.map((g) => (
              <option key={g}>{g}</option>
            ))}
          </select>
        )}
        <select aria-label="How much time" className={select} value={filters.length} onChange={(e) => setFilters({ ...filters, length: e.target.value as PickFilters["length"] })}>
          <option value="any">Any length</option>
          <option value="short">Under 45 minutes</option>
          <option value="evening">Under 2 hours</option>
        </select>
        <label className="flex items-center gap-2 text-sm text-white/70">
          <input type="checkbox" checked={filters.unwatchedOnly} onChange={(e) => setFilters({ ...filters, unwatchedOnly: e.target.checked })} />
          Only things I haven&apos;t watched
        </label>
        <button type="button" data-testid="pick-button" onClick={() => setPick(pickForMe(items, filters))} className="rounded-full bg-white px-4 py-1.5 text-sm font-semibold text-black">
          Pick something for me
        </button>
      </div>
      {pick === null && <p className="text-sm text-white/60">Nothing matches those choices. Try fewer filters.</p>}
      {pick && (
        <div className="flex flex-wrap items-center gap-3" data-testid="pick-result">
          <button type="button" onClick={() => onOpen(pick)} className="text-left text-lg font-semibold text-white underline-offset-4 hover:underline">
            {pick.media_type === "episode" ? `${showName(pick)} · ${displayTitle(pick)}` : displayTitle(pick)}
          </button>
          <button type="button" onClick={() => onPlay(pick)} className="flex items-center gap-1 rounded-full bg-white/10 px-3 py-1 text-sm text-white">
            <Play size={14} /> Play
          </button>
        </div>
      )}
    </section>
  );
}
