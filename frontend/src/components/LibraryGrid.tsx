"use client";

// A grid of movies or shows with sorting, a genre filter and a "show hidden"
// switch. The entries are prepared by the page (see page.tsx).

import { useMemo, useState } from "react";
import { PosterCard } from "@/components/PosterCard";
import { SORT_LABELS, type SortKey, sortItems } from "@/lib/library";

export type GridEntry = {
  key: string;
  name: string;
  subtitle?: string;
  year: number | null;
  added: string | null;
  rating: number | null;
  genres: string[];
  posterPath: string | null;
  progress: number;
  watched: boolean;
  hidden: boolean;
  onOpen: () => void;
};

type Props = {
  title: string;
  entries: GridEntry[];
  showHidden: boolean;
  onShowHiddenChange: (value: boolean) => void;
  emptyText: string;
};

export function LibraryGrid({ title, entries, showHidden, onShowHiddenChange, emptyText }: Props) {
  const [sort, setSort] = useState<SortKey>("title");
  const [genre, setGenre] = useState("");
  const genres = useMemo(() => [...new Set(entries.flatMap((e) => e.genres))].sort(), [entries]);
  const shown = useMemo(() => {
    const filtered = genre ? entries.filter((e) => e.genres.includes(genre)) : entries;
    return sortItems(filtered, sort);
  }, [entries, genre, sort]);
  const select = "rounded-full bg-surface px-3 py-1.5 text-sm text-white ring-1 ring-white/10";

  return (
    <section className="space-y-5" aria-label={title}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h2 className="text-2xl font-bold tracking-tight text-white">
          {title} <span className="text-base font-normal text-white/40">{shown.length}</span>
        </h2>
        <div className="flex flex-wrap items-center gap-2">
          <select aria-label="Sort by" data-testid="sort-select" className={select} value={sort} onChange={(e) => setSort(e.target.value as SortKey)}>
            {(Object.keys(SORT_LABELS) as SortKey[]).map((key) => (
              <option key={key} value={key}>
                {SORT_LABELS[key]}
              </option>
            ))}
          </select>
          {genres.length > 0 && (
            <select aria-label="Genre" data-testid="genre-select" className={select} value={genre} onChange={(e) => setGenre(e.target.value)}>
              <option value="">All genres</option>
              {genres.map((g) => (
                <option key={g} value={g}>
                  {g}
                </option>
              ))}
            </select>
          )}
          <label className="flex items-center gap-2 text-sm text-white/60">
            <input type="checkbox" checked={showHidden} onChange={(e) => onShowHiddenChange(e.target.checked)} />
            Show hidden
          </label>
        </div>
      </div>
      {shown.length === 0 ? (
        <p className="text-white/50">{emptyText}</p>
      ) : (
        <div className="grid grid-cols-2 gap-5 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
          {shown.map((entry) => (
            <PosterCard
              key={entry.key}
              title={entry.name}
              subtitle={entry.subtitle}
              posterPath={entry.posterPath}
              progress={entry.progress}
              watched={entry.watched}
              hidden={entry.hidden}
              onClick={entry.onOpen}
            />
          ))}
        </div>
      )}
    </section>
  );
}
