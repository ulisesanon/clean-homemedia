"use client";

// What people have requested, and how it's going.

import { SafeImage } from "@/components/SafeImage";
import { useEffect, useState } from "react";
import { listRequests, type RequestInfo, tmdbImage } from "@/lib/api";

const LABEL: Record<RequestInfo["status"], string> = {
  sent: "Downloading / searching",
  pending: "Waiting (no download app connected)",
  failed: "Failed",
  available: "In the library",
};

export function RequestsView() {
  const [data, setData] = useState<Awaited<ReturnType<typeof listRequests>> | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    listRequests()
      .then(setData)
      .catch((err: unknown) => setError(err instanceof Error ? err.message : String(err)));
  }, []);
  return (
    <section aria-label="Requests" className="space-y-4">
      <h2 className="text-2xl font-bold tracking-tight text-white">Requests</h2>
      <p className="text-sm text-white/60">
        Use the search bar to find a title you don&apos;t have and press &quot;Request title&quot;.{" "}
        {data && `Radarr (movies): ${data.radarr ? "connected" : "not connected"} · Sonarr (shows): ${data.sonarr ? "connected" : "not connected"}`}
      </p>
      {error && <p className="text-rose-300">{error}</p>}
      {data?.requests.length === 0 && <p className="text-white/50">No requests yet.</p>}
      <ul className="space-y-2">
        {data?.requests.map((r) => (
          <li key={r.id} data-testid="request-row" className="flex items-center gap-3 rounded-2xl bg-surface p-3 ring-1 ring-white/10">
            <span className="h-16 w-11 shrink-0 overflow-hidden rounded bg-white/10">
                <SafeImage src={tmdbImage(r.poster_path, "w185")} className="h-full w-full object-cover" />
              </span>
            <span className="flex-1">
              <span className="block font-semibold text-white">
                {r.title} {r.year && <span className="text-white/40">({r.year})</span>}
              </span>
              <span className="block text-xs text-white/50">{r.detail}</span>
            </span>
            <span className={r.status === "failed" ? "text-sm text-rose-300" : r.status === "available" ? "text-sm text-emerald-300" : "text-sm text-white/70"}>
              {LABEL[r.status]}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
