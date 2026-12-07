"use client";

// The small player in the corner. When you switch to another tab while
// something plays, the player shrinks to the bottom-right corner instead of
// stopping: the same <video> keeps playing. This is its title line, with
// "Open" (back to the full player) and "Close".

import { Maximize2, X } from "lucide-react";

// The player's frame while docked: fixed bottom-right, never wider than the
// screen (16px gutter each side on a phone).
export const DOCKED_FRAME =
  "stage fixed right-4 bottom-4 z-40 w-[min(22rem,calc(100vw-2rem))] space-y-2 rounded-2xl bg-field/95 p-2 shadow-2xl shadow-black/60 ring-1 ring-line backdrop-blur-xl";

type Props = {
  label: string; // "Now playing" or "Live TV"
  title: string;
  onExpand?: () => void;
  onClose?: () => void;
};

export function DockedBar({ label, title, onExpand, onClose }: Props) {
  return (
    <div className="flex items-center gap-2 px-1" data-testid="docked-player">
      <div className="min-w-0 flex-1">
        <p className="text-[10px] font-semibold tracking-widest text-white/60 uppercase">{label}</p>
        <p className="truncate text-sm font-semibold text-white">{title}</p>
      </div>
      {onExpand && (
        <button
          type="button"
          onClick={onExpand}
          aria-label={`Open the player: ${title}`}
          className="rounded-full p-2 text-white/70 outline-none hover:bg-white/10 hover:text-white focus-visible:ring-2 focus-visible:ring-white"
        >
          <Maximize2 size={16} aria-hidden />
        </button>
      )}
      {onClose && (
        <button
          type="button"
          onClick={onClose}
          aria-label="Stop playing"
          className="rounded-full p-2 text-white/70 outline-none hover:bg-white/10 hover:text-white focus-visible:ring-2 focus-visible:ring-white"
        >
          <X size={16} aria-hidden />
        </button>
      )}
    </div>
  );
}
