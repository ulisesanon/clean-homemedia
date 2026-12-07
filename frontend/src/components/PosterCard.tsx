"use client";

// A poster card, tvOS style: lifts and glows on hover/focus. Shows the TMDB
// poster if there is one, otherwise a coloured placeholder with the first
// letter. A bar shows how far in you are (also during a rewatch); a tick means finished before.
//
// The lift is plain CSS (not an animation library per card): a grid can hold
// thousands of these, and a JavaScript animation object for each one made
// big libraries slow to draw and heavy on memory.

import { CheckCircle2, EyeOff } from "lucide-react";
import { useState } from "react";
import { tmdbImage } from "@/lib/api";
import { cn } from "@/lib/utils";

type Props = {
  title: string;
  subtitle?: string;
  posterPath: string | null;
  imageSrc?: string; // a picture by address instead (the sample posters in public/)
  progress?: number; // 0 to 1
  watched?: boolean;
  hidden?: boolean;
  selected?: boolean;
  wide?: boolean; // 16:9 (for episodes) instead of 2:3
  onClick: () => void;
  testId?: string;
};

function hue(text: string): number {
  let hash = 0;
  for (const char of text) hash = (hash * 31 + char.charCodeAt(0)) % 360;
  return hash;
}

export function PosterCard({ title, subtitle, posterPath, imageSrc, progress = 0, watched, hidden, selected, wide, onClick, testId = "poster-card" }: Props) {
  const [broken, setBroken] = useState(false);
  const image = broken ? null : (imageSrc ?? tmdbImage(posterPath, wide ? "w780" : "w342"));
  const h = hue(title);
  return (
    <button
      type="button"
      onClick={onClick}
      aria-label={title}
      data-testid={testId}
      className={cn(
        "group w-full overflow-hidden rounded-2xl text-left outline-none",
        "transition-transform duration-200 ease-out motion-reduce:transition-none",
        "hover:-translate-y-1 hover:scale-105 focus-visible:-translate-y-1 focus-visible:scale-105 active:scale-[0.98]",
        "bg-surface shadow-xl ring-1 shadow-black/40 ring-white/10 focus-visible:ring-2 focus-visible:ring-white/80",
        selected && "ring-2 ring-accent",
        hidden && "opacity-60",
      )}
    >
      <div
        className={cn("stage relative w-full", wide ? "aspect-video" : "aspect-[2/3]")}
        style={{ background: `linear-gradient(135deg, hsl(${h} 70% 32%), hsl(${(h + 40) % 360} 65% 14%))` }}
      >
        {image ? (
          // eslint-disable-next-line @next/next/no-img-element
          <img src={image} alt="" loading="lazy" referrerPolicy="no-referrer" onError={() => setBroken(true)} className="h-full w-full object-cover" />
        ) : (
          <span className="absolute inset-0 flex items-center justify-center text-5xl font-bold text-white/25 select-none">
            {title.charAt(0).toUpperCase()}
          </span>
        )}
        {watched && <CheckCircle2 className="absolute top-2 right-2 rounded-full bg-black/60 text-emerald-300" size={22} aria-label="Watched" />}
        {hidden && <EyeOff className="absolute top-2 left-2 rounded-full bg-black/60 p-0.5 text-white/80" size={22} aria-label="Hidden" />}
        {progress > 0 && progress < 0.95 && (
          <div className="absolute inset-x-0 bottom-0 h-1 bg-white/20">
            <div className="h-full bg-accent" style={{ width: `${Math.min(100, progress * 100)}%` }} />
          </div>
        )}
      </div>
      <div className="space-y-0.5 p-3">
        <p className="truncate text-sm font-semibold text-white">{title}</p>
        {subtitle && <p className="truncate text-xs text-white/60">{subtitle}</p>}
      </div>
    </button>
  );
}
