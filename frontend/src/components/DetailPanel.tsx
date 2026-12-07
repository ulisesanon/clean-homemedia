"use client";

// Details of one movie or episode: picture, description, year, genres, cast,
// rating, and the actions: play/resume, mark watched or unwatched, hide,
// watch the trailer, start a Watch Party, and "More like this".

import { Check, Eye, EyeOff, Film, Play, RotateCcw, Users, X } from "lucide-react";
import { MediaRow, RowItem } from "@/components/MediaRow";
import { PosterCard } from "@/components/PosterCard";
import { SafeImage } from "@/components/SafeImage";
import { type MediaItem, tmdbImage } from "@/lib/api";
import { displayTitle, isStarted, isWatched, showName, similarTo } from "@/lib/library";
import { usePanelFocus } from "@/lib/usePanelFocus";
import { cn, formatDuration } from "@/lib/utils";

type Props = {
  item: MediaItem;
  library: MediaItem[];
  busy: boolean;
  onPlay: (item: MediaItem) => void;
  onWatched: (item: MediaItem, watched: boolean) => void;
  onHidden: (item: MediaItem, hidden: boolean) => void;
  onParty: (item: MediaItem) => void;
  onOpen: (item: MediaItem) => void;
  onClose: () => void;
};

export function DetailPanel({ item, library, busy, onPlay, onWatched, onHidden, onParty, onOpen, onClose }: Props) {
  const panel = usePanelFocus<HTMLElement>({ focusKey: item.id, onClose });
  const backdrop = tmdbImage(item.backdrop_path, "w1280");
  const similar = similarTo(item, library);
  const button = "flex items-center gap-2 rounded-full px-4 py-2 text-sm font-semibold ring-1 ring-white/10 disabled:opacity-50";
  const facts = [
    item.year,
    item.certification,
    item.duration_seconds ? formatDuration(item.duration_seconds) : null,
    item.rating ? `★ ${item.rating.toFixed(1)}` : null,
    (item.genres ?? []).join(", ") || null,
  ].filter(Boolean);

  return (
    <section
      {...panel}
      data-testid="detail-panel"
      aria-label={`Details: ${displayTitle(item)}`}
      className="overflow-hidden rounded-3xl bg-surface ring-1 ring-white/10 outline-none"
    >
      <div className={cn("relative", backdrop && "stage")}>
        {backdrop && <div className="h-56 w-full bg-black/40 sm:h-72" />}
        <SafeImage src={backdrop} className="absolute inset-0 h-56 w-full object-cover opacity-50 sm:h-72" />
        <button type="button" onClick={onClose} aria-label="Close details" className={cn("absolute top-4 right-4 rounded-full bg-black/60 p-2 text-white hover:bg-black/80", !backdrop && "stage")}>
          <X size={18} />
        </button>
        <div className={backdrop ? "absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/90 to-transparent p-6" : "p-6"}>
          {item.media_type === "episode" && <p className="text-sm font-semibold text-white/60">{showName(item)}</p>}
          <h2 className="text-3xl font-bold tracking-tight text-white">{displayTitle(item)}</h2>
          <p className="mt-1 text-sm text-white/60">{facts.join(" · ")}</p>
        </div>
      </div>
      <div className="space-y-5 p-6">
        <div className="flex flex-wrap gap-2">
          <button type="button" data-testid="play-button" onClick={() => onPlay(item)} className={`${button} bg-white text-black`}>
            <Play size={16} /> {isStarted(item) ? `Resume from ${formatDuration(item.position_seconds)}` : "Play"}
          </button>
          {isWatched(item) ? (
            <button type="button" disabled={busy} onClick={() => onWatched(item, false)} className={`${button} bg-white/10 text-white`}>
              <RotateCcw size={16} /> Mark unwatched
            </button>
          ) : (
            <button type="button" disabled={busy} data-testid="mark-watched" onClick={() => onWatched(item, true)} className={`${button} bg-white/10 text-white`}>
              <Check size={16} /> Mark watched
            </button>
          )}
          <button type="button" disabled={busy} onClick={() => onHidden(item, !item.hidden)} className={`${button} bg-white/10 text-white`}>
            {item.hidden ? <Eye size={16} /> : <EyeOff size={16} />} {item.hidden ? "Unhide" : "Hide"}
          </button>
          {item.trailer_key && (
            <a
              href={`https://www.youtube.com/watch?v=${encodeURIComponent(item.trailer_key)}`}
              target="_blank"
              rel="noopener noreferrer"
              className={`${button} bg-white/10 text-white`}
            >
              <Film size={16} /> Trailer
            </a>
          )}
          <button type="button" onClick={() => onParty(item)} className={`${button} bg-white/10 text-white`}>
            <Users size={16} /> Watch Party
          </button>
        </div>
        {item.overview && <p className="max-w-3xl text-white/80">{item.overview}</p>}
        {item.cast_names && item.cast_names.length > 0 && (
          <p className="text-sm text-white/60">
            <span className="text-white/70">Starring:</span> {item.cast_names.slice(0, 6).join(", ")}
          </p>
        )}
        {!item.overview && !item.poster_path && (
          <p className="text-sm text-white/60">No details yet. With a TMDB key (see docs), posters and descriptions appear here.</p>
        )}
        {similar.length > 0 && (
          <MediaRow title="More like this" testId="more-like-this">
            {similar.map((other) => (
              <RowItem key={other.id}>
                <PosterCard
                  title={other.media_type === "episode" ? showName(other) : displayTitle(other)}
                  posterPath={other.poster_path}
                  watched={isWatched(other)}
                  onClick={() => onOpen(other)}
                />
              </RowItem>
            ))}
          </MediaRow>
        )}
      </div>
    </section>
  );
}
