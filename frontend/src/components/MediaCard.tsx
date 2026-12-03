"use client";

// One video in the library, as a tvOS-style card: it lifts and glows when
// you hover or focus it, shows the video's details, and a progress bar if
// you've started watching it.

import { motion } from "framer-motion";
import { CheckCircle2, Play } from "lucide-react";
import type { MediaItem } from "@/lib/api";
import { cn, formatDuration, resolutionLabel } from "@/lib/utils";

// Each title gets its own color, so cards are easy to tell apart without artwork.
function artworkHue(title: string): number {
  let hash = 0;
  for (const char of title) hash = (hash * 31 + char.charCodeAt(0)) % 360;
  return hash;
}

type Props = {
  item: MediaItem;
  isPlaying: boolean;
  onPlay: () => void;
};

export function MediaCard({ item, isPlaying, onPlay }: Props) {
  const hue = artworkHue(item.title);
  const watchedShare =
    item.duration_seconds && item.position_seconds > 0
      ? Math.min(1, item.position_seconds / item.duration_seconds)
      : 0;
  const inProgress = !item.completed && watchedShare > 0;

  return (
    <motion.button
      type="button"
      onClick={onPlay}
      aria-label={`Play ${item.title}`}
      aria-pressed={isPlaying}
      data-testid="media-card"
      whileHover={{ scale: 1.05, y: -4 }}
      whileFocus={{ scale: 1.05, y: -4 }}
      whileTap={{ scale: 0.98 }}
      transition={{ type: "spring", stiffness: 350, damping: 25 }}
      className={cn(
        "group w-full overflow-hidden rounded-2xl text-left outline-none",
        "bg-surface ring-1 ring-white/10 shadow-xl shadow-black/40",
        "hover:shadow-2xl hover:shadow-black/60 focus-visible:ring-2 focus-visible:ring-white/80",
        isPlaying && "ring-2 ring-accent",
      )}
    >
      {/* Artwork area (16:9) */}
      <div
        className="relative aspect-video w-full"
        style={{
          background: `linear-gradient(135deg, hsl(${hue} 70% 32%), hsl(${(hue + 40) % 360} 65% 14%))`,
        }}
      >
        <span className="absolute inset-0 flex items-center justify-center text-5xl font-bold text-white/25 select-none">
          {item.title.charAt(0).toUpperCase()}
        </span>
        {/* Play badge, shown on hover/focus */}
        <span className="absolute inset-0 flex items-center justify-center opacity-0 transition-opacity group-hover:opacity-100 group-focus-visible:opacity-100">
          <span className="rounded-full bg-white/90 p-3 text-black shadow-lg">
            <Play size={22} fill="currentColor" />
          </span>
        </span>
        <span className="absolute right-2 bottom-2 rounded-md bg-black/60 px-1.5 py-0.5 text-xs font-medium text-white/90 backdrop-blur">
          {formatDuration(item.duration_seconds)}
        </span>
        {item.completed && (
          <span className="absolute top-2 right-2 flex items-center gap-1 rounded-full bg-black/60 px-2 py-0.5 text-xs font-medium text-white backdrop-blur">
            <CheckCircle2 size={14} /> Watched
          </span>
        )}
        {/* Watch progress bar */}
        {inProgress && (
          <div className="absolute inset-x-0 bottom-0 h-1 bg-white/20" aria-hidden>
            <div className="h-full bg-white" style={{ width: `${watchedShare * 100}%` }} />
          </div>
        )}
      </div>

      {/* Details */}
      <div className="space-y-1 px-4 py-3">
        <div className="truncate font-semibold text-white">{item.title}</div>
        <div className="truncate text-xs text-white/50">
          {resolutionLabel(item.width, item.height)} · {item.video_codec ?? "unknown video"} /{" "}
          {item.audio_codec ?? "no audio"}
        </div>
        {inProgress && (
          <div data-testid="resume-label" className="text-xs font-medium text-accent">
            Resume from {formatDuration(item.position_seconds)}
          </div>
        )}
      </div>
    </motion.button>
  );
}
