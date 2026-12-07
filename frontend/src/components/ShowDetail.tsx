"use client";

// One show: its seasons and episodes, with watched marks and progress.

import { Check, Play, X } from "lucide-react";
import { useState } from "react";
import { SafeImage } from "@/components/SafeImage";
import { type MediaItem, tmdbImage } from "@/lib/api";
import { episodeLabel, isStarted, isWatched, type Show } from "@/lib/library";
import { usePanelFocus } from "@/lib/usePanelFocus";
import { cn, formatDuration } from "@/lib/utils";

type Props = {
  show: Show;
  initialSeason?: number | null;
  onOpenEpisode: (episode: MediaItem) => void;
  onPlay: (episode: MediaItem) => void;
  onClose: () => void;
};

export function ShowDetail({ show, initialSeason, onOpenEpisode, onPlay, onClose }: Props) {
  const panel = usePanelFocus<HTMLElement>({ focusKey: show.key, onClose });
  const [seasonNumber, setSeasonNumber] = useState(initialSeason ?? show.seasons[0]?.number ?? 0);
  const season = show.seasons.find((s) => s.number === seasonNumber) ?? show.seasons[0];
  const upNext = show.episodes.find((e) => !e.completed) ?? show.episodes[0];
  const poster = tmdbImage(show.poster_path, "w342");

  return (
    <section {...panel} data-testid="show-detail" aria-label={show.name} className="space-y-5 rounded-3xl bg-surface p-6 ring-1 ring-white/10 outline-none">
      <div className="flex gap-5">
        <SafeImage src={poster} className="hidden w-32 self-start rounded-xl sm:block" />
        <div className="flex-1 space-y-2">
          <div className="flex items-start justify-between gap-3">
            <h2 className="text-3xl font-bold tracking-tight text-white">{show.name}</h2>
            <button type="button" onClick={onClose} aria-label="Close show" className="rounded-full bg-white/10 p-2 text-white hover:bg-white/20">
              <X size={18} />
            </button>
          </div>
          <p className="text-sm text-white/60">
            {[show.year, show.genres.join(", "), `${show.episodes.length} episode${show.episodes.length === 1 ? "" : "s"}`].filter(Boolean).join(" · ")}
          </p>
          {show.overview && <p className="max-w-3xl text-sm text-white/80">{show.overview}</p>}
          {upNext && (
            <button type="button" onClick={() => onPlay(upNext)} className="flex items-center gap-2 rounded-full bg-white px-4 py-2 text-sm font-semibold text-black">
              <Play size={16} /> {isStarted(upNext) ? "Resume" : "Play"} {episodeLabel(upNext)}
            </button>
          )}
        </div>
      </div>

      {show.seasons.length > 1 && (
        <div role="tablist" aria-label="Seasons" className="flex flex-wrap gap-2">
          {show.seasons.map((s) => (
            <button
              key={s.number}
              type="button"
              role="tab"
              aria-selected={s.number === season?.number}
              onClick={() => setSeasonNumber(s.number)}
              className={cn("rounded-full px-4 py-1.5 text-sm", s.number === season?.number ? "bg-white text-black" : "bg-white/10 text-white")}
            >
              {s.number === 0 ? "Specials" : `Season ${s.number}`}
            </button>
          ))}
        </div>
      )}

      <ol className="space-y-2">
        {season?.episodes.map((episode) => {
          const share = episode.duration_seconds ? episode.position_seconds / episode.duration_seconds : 0;
          return (
            <li key={episode.id}>
              <button
                type="button"
                data-testid="episode-row"
                onClick={() => onOpenEpisode(episode)}
                className="flex w-full items-center gap-4 rounded-2xl bg-white/5 p-3 text-left hover:bg-white/10"
              >
                <span className="w-10 text-center font-mono text-white/60">{episode.episode_number ?? "–"}</span>
                <span className="flex-1">
                  <span className="block font-semibold text-white">{episode.episode_title ?? episodeLabel(episode)}</span>
                  <span className="block text-xs text-white/60">
                    {episode.duration_seconds ? formatDuration(episode.duration_seconds) : ""}
                    {isStarted(episode) ? ` · ${Math.round(share * 100)}% watched` : ""}
                  </span>
                </span>
                {isWatched(episode) && <Check className="text-emerald-300" size={18} aria-label="Watched" />}
              </button>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
