"use client";

// A grid of movies or shows with sorting, a genre filter and a "show hidden"
// switch. The entries are prepared by the page (see page.tsx).
//
// Built for big libraries (measured with 5,000 titles: drawing all 3,333
// movie posters at once froze the page for 2.2 s):
// - Posters are drawn PAGE_SIZE at a time: the next batch is added before you
//   scroll to it (an IntersectionObserver watches a marker under the grid).
// - The grid only redraws when its entries change, and then each poster only
//   if its own details changed (GridCard), so opening a title or a progress
//   save doesn't redraw thousands of posters.

import { memo, useEffect, useMemo, useRef, useState } from "react";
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

// About 10 rows on a wide screen.
const PAGE_SIZE = 60;

type Props = {
  title: string;
  entries: GridEntry[];
  showHidden: boolean;
  onShowHiddenChange: (value: boolean) => void;
  emptyText: string;
};

export const LibraryGrid = memo(function LibraryGrid({ title, entries, showHidden, onShowHiddenChange, emptyText }: Props) {
  const [sort, setSort] = useState<SortKey>("title");
  const [genre, setGenre] = useState("");
  const genres = useMemo(() => [...new Set(entries.flatMap((e) => e.genres))].sort(), [entries]);
  const shown = useMemo(() => {
    const filtered = genre ? entries.filter((e) => e.genres.includes(genre)) : entries;
    return sortItems(filtered, sort);
  }, [entries, genre, sort]);

  // How many posters are drawn so far: back to the first batch when the
  // order or filter changes, then more as you scroll.
  const [limit, setLimit] = useState(PAGE_SIZE);
  useEffect(() => setLimit(PAGE_SIZE), [sort, genre, showHidden]);
  const marker = useRef<HTMLDivElement>(null);
  const more = shown.length > limit;
  useEffect(() => {
    const element = marker.current;
    if (!element || !more) return;
    // Start drawing the next batch while it's still well below the screen.
    const observer = new IntersectionObserver(
      (seen) => {
        if (seen.some((entry) => entry.isIntersecting)) setLimit((l) => l + PAGE_SIZE);
      },
      { rootMargin: "1500px 0px" },
    );
    observer.observe(element);
    return () => observer.disconnect();
  }, [more, limit]);
  const select = "rounded-full bg-surface px-3 py-1.5 text-sm text-white ring-1 ring-white/10";

  return (
    <section className="space-y-5" aria-label={title}>
      <div className="flex flex-wrap items-end justify-between gap-3">
        <h2 className="text-2xl font-bold tracking-tight text-white">
          {title} <span className="text-base font-normal text-white/60">{shown.length}</span>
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
        <p className="text-white/60">{emptyText}</p>
      ) : (
        <>
          <div className="grid grid-cols-2 gap-5 sm:grid-cols-3 md:grid-cols-4 lg:grid-cols-6">
            {shown.slice(0, limit).map((entry) => (
              <GridCard key={entry.key} entry={entry} />
            ))}
          </div>
          {more && <div ref={marker} data-testid="grid-more" aria-hidden className="h-px" />}
        </>
      )}
    </section>
  );
});

// One poster. Redrawn only when what it shows changes. A new onOpen alone
// doesn't count: it always opens the same title.
const GridCard = memo(
  function GridCard({ entry }: { entry: GridEntry }) {
    return (
      <PosterCard
        title={entry.name}
        subtitle={entry.subtitle}
        posterPath={entry.posterPath}
        progress={entry.progress}
        watched={entry.watched}
        hidden={entry.hidden}
        onClick={entry.onOpen}
      />
    );
  },
  (before, after) =>
    before.entry.name === after.entry.name &&
    before.entry.subtitle === after.entry.subtitle &&
    before.entry.posterPath === after.entry.posterPath &&
    before.entry.progress === after.entry.progress &&
    before.entry.watched === after.entry.watched &&
    before.entry.hidden === after.entry.hidden,
);
