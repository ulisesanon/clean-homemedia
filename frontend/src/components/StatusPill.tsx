"use client";

// A small status badge showing whether the backend is reachable, plus its
// transcoding setting and media folder.

import { Cpu, FolderOpen } from "lucide-react";
import type { Health } from "@/lib/api";
import { cn } from "@/lib/utils";

type Props = {
  health: Health | null;
  error: string | null;
};

export function StatusPill({ health, error }: Props) {
  const state = error ? "down" : health ? "up" : "checking";
  return (
    <div
      id="status"
      data-testid="backend-status"
      className="flex flex-wrap items-center gap-x-4 gap-y-1 rounded-full bg-surface px-4 py-2 text-xs text-white/70 ring-1 ring-white/10 backdrop-blur"
    >
      <span className="flex items-center gap-2 font-semibold">
        <span
          className={cn(
            "h-2 w-2 rounded-full",
            state === "up" && "bg-emerald-400 shadow-[0_0_8px] shadow-emerald-400",
            state === "down" && "bg-rose-500",
            state === "checking" && "animate-pulse bg-white/40",
          )}
        />
        {state === "up" && <span className="text-white">Backend reachable ({health?.status})</span>}
        {state === "down" && <span className="text-rose-300">Backend unreachable: {error}</span>}
        {state === "checking" && "Checking backend…"}
      </span>
      {health && (
        <>
          <span className="flex items-center gap-1" title="Hardware transcoding">
            <Cpu size={14} /> HW accel: {health.transcode_hw_accel}
          </span>
          <span className="flex items-center gap-1" title="Media folder">
            <FolderOpen size={14} /> {health.media_dir}
          </span>
        </>
      )}
    </div>
  );
}
