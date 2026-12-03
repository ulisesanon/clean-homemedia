"use client";

// The "Scan Media" button, with an animated loader while scanning and a
// summary of what the scan found.

import { AlertTriangle, RefreshCw } from "lucide-react";
import { DotLoader } from "@/components/ui/dot-loader";
import type { ScanSummary } from "@/lib/api";
import { orbitFrames } from "@/lib/loader-frames";
import { cn } from "@/lib/utils";

type Props = {
  scanning: boolean;
  result: ScanSummary | null;
  error: string | null;
  onScan: () => void;
};

export function ScanPanel({ scanning, result, error, onScan }: Props) {
  return (
    <div className="space-y-3">
      <div className="flex items-center gap-4">
        <button
          type="button"
          onClick={onScan}
          disabled={scanning}
          className={cn(
            "flex items-center gap-2 rounded-full px-5 py-2.5 text-sm font-semibold transition",
            "bg-white text-black hover:scale-105 focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none",
            "disabled:cursor-wait disabled:bg-white/20 disabled:text-white/70 disabled:hover:scale-100",
          )}
        >
          <RefreshCw size={16} className={cn(scanning && "animate-spin")} />
          {scanning ? "Scanning…" : "Scan Media"}
        </button>
        {scanning && (
          <span className="flex items-center gap-3 text-sm text-white/60" aria-live="polite">
            <DotLoader frames={orbitFrames} duration={70} data-testid="scan-loader" />
            Looking for videos…
          </span>
        )}
      </div>

      {error && (
        <p role="alert" className="flex items-center gap-2 text-sm text-rose-300">
          <AlertTriangle size={16} /> Scan failed: {error}
        </p>
      )}

      {result && !scanning && (
        <div role="status" className="rounded-xl bg-surface p-3 text-sm text-white/80 ring-1 ring-white/10">
          <p>
            Found <b className="text-white">{result.files_found}</b> video{result.files_found === 1 ? "" : "s"}:{" "}
            {result.added} added, {result.updated} updated, {result.skipped} skipped, {result.removed} removed (no
            longer in the folder).
          </p>
          {result.errors.length > 0 && (
            <ul className="mt-2 space-y-1 text-amber-300">
              {result.errors.map((e) => (
                <li key={e.file} className="flex gap-2">
                  <AlertTriangle size={14} className="mt-0.5 shrink-0" />
                  <span>
                    <span className="font-mono text-xs">{e.file}</span>: {e.error}
                  </span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}
