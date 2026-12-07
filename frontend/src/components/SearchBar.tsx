"use client";

// The search bar. Looks in your library and, for titles you don't have yet,
// in TMDB. Titles not in the library get a "Request title" button, which
// hands them to Radarr (movies) or Sonarr (shows) to download.

import { SafeImage } from "@/components/SafeImage";
import { CheckCircle2, Loader2, Plus, Search, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { type LibraryHit, type OnlineResult, requestTitle, search, type SearchResults, tmdbImage } from "@/lib/api";

type Props = { onOpenLibraryHit: (hit: LibraryHit) => void; autoFocus?: boolean };

// A request that already went out should not be sent again. A "pending" one
// (saved while Radarr/Sonarr wasn't connected) keeps its button: sending it
// again is the only way it goes out (CodeRabbit).
function alreadyRequested(result: OnlineResult): boolean {
  const status = result.request?.status;
  return status === "sent" || status === "available";
}

export function SearchBar({ onOpenLibraryHit, autoFocus = false }: Props) {
  const [query, setQuery] = useState("");
  const [results, setResults] = useState<SearchResults | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [requesting, setRequesting] = useState<number | null>(null);
  const box = useRef<HTMLDivElement>(null);

  // Search 300 ms after typing stops; an older search still running is cancelled.
  useEffect(() => {
    const text = query.trim();
    if (text.length < 2) {
      setResults(null);
      setError(null);
      return;
    }
    const controller = new AbortController();
    const timer = setTimeout(() => {
      setLoading(true);
      search(text, controller.signal)
        .then((r) => {
          setResults(r);
          setError(null);
        })
        .catch((err: unknown) => {
          if (!controller.signal.aborted) setError(err instanceof Error ? err.message : String(err));
        })
        .finally(() => {
          if (!controller.signal.aborted) setLoading(false);
        });
    }, 300);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [query]);

  // Close the results when clicking elsewhere.
  useEffect(() => {
    const onClick = (event: MouseEvent) => {
      if (box.current && !box.current.contains(event.target as Node)) setResults(null);
    };
    document.addEventListener("mousedown", onClick);
    return () => document.removeEventListener("mousedown", onClick);
  }, []);

  async function request(result: OnlineResult) {
    setRequesting(result.tmdb_id);
    try {
      const info = await requestTitle(result.tmdb_id, result.media_type);
      setResults((r) =>
        r && { ...r, online: r.online.map((o) => (o.tmdb_id === result.tmdb_id && o.media_type === result.media_type ? { ...o, request: info } : o)) },
      );
    } catch (err) {
      setError(err instanceof Error ? err.message : String(err));
    } finally {
      setRequesting(null);
    }
  }

  const open = results !== null || error !== null;
  return (
    <div ref={box} className="relative w-full">
      <label className="flex items-center gap-2 rounded-full bg-white/5 px-4 py-2 ring-1 ring-white/10 focus-within:ring-2 focus-within:ring-accent">
        <Search size={16} className="text-white/60" />
        <input
          data-testid="search-input"
          type="search"
          autoFocus={autoFocus}
          value={query}
          onChange={(e) => setQuery(e.target.value)}
          placeholder="Search movies and shows"
          aria-label="Search movies and shows"
          className="w-full bg-transparent text-white outline-none placeholder:text-white/50"
        />
        {loading && <Loader2 size={16} className="animate-spin text-white/60" />}
        {query && (
          <button type="button" aria-label="Clear search" onClick={() => setQuery("")} className="text-white/60 hover:text-white">
            <X size={16} />
          </button>
        )}
      </label>

      {/* Allow 8.25rem for the fixed taskbar offset, panel padding, input, and gap. */}
      {open && (
        <div data-testid="search-results" className="absolute z-40 mt-2 max-h-[min(65vh,calc(100dvh-8.25rem))] w-full overflow-y-auto rounded-2xl bg-[#111318] p-3 shadow-2xl ring-1 ring-white/10">
          {error && <p className="p-2 text-sm text-rose-300">{error}</p>}
          {results && (
            <>
              <p className="px-2 pt-1 pb-2 text-xs font-semibold tracking-widest text-white/60 uppercase">In your library</p>
              {results.library.length === 0 && <p className="px-2 pb-2 text-sm text-white/60">Nothing matching in your library.</p>}
              {results.library.map((hit) => (
                <button
                  key={hit.kind === "movie" ? `m${hit.media_id}` : `s${hit.show_key ?? hit.show_title}`}
                  type="button"
                  onClick={() => {
                    onOpenLibraryHit(hit);
                    setResults(null);
                  }}
                  className="flex w-full items-center gap-2 rounded-xl px-2 py-2 text-left text-white hover:bg-white/10"
                >
                  <CheckCircle2 size={14} className="text-emerald-300" /> {hit.title}
                  <span className="text-xs text-white/60">{hit.kind === "show" ? "Show" : "Movie"}</span>
                </button>
              ))}

              {results.can_request && (
                <>
                  <p className="px-2 pt-3 pb-2 text-xs font-semibold tracking-widest text-white/60 uppercase">Not in your library</p>
                  {!results.tmdb && (
                    <p className="px-2 pb-2 text-sm text-white/60">To find titles you don&apos;t have yet, add a TMDB key (TMDB_API_KEY) to .env.</p>
                  )}
                  {results.online_error && <p className="px-2 pb-2 text-sm text-amber-300">TMDB: {results.online_error}</p>}
                  {results.online.map((result) => (
                    <div key={`${result.media_type}${result.tmdb_id}`} data-testid="online-result" className="flex items-center gap-3 rounded-xl px-2 py-2 hover:bg-white/5">
                      <span className="h-16 w-11 shrink-0 overflow-hidden rounded bg-white/10">
                <SafeImage src={tmdbImage(result.poster_path, "w185")} className="h-full w-full object-cover" />
              </span>
                      <span className="min-w-0 flex-1">
                        <span className="block truncate text-white">
                          {result.title} {result.year && <span className="text-white/60">({result.year})</span>}
                        </span>
                        <span className="block text-xs text-white/60">{result.media_type === "tv" ? "Show" : "Movie"}</span>
                      </span>
                      {result.in_library ? (
                        <span className="flex items-center gap-1 text-xs text-emerald-300">
                          <CheckCircle2 size={14} /> In library
                        </span>
                      ) : alreadyRequested(result) ? (
                        <button
                          type="button"
                          disabled
                          data-testid="requested-button"
                          title={result.request?.detail ?? "Already requested"}
                          className="flex shrink-0 cursor-not-allowed items-center gap-1 rounded-full bg-white/10 px-3 py-1.5 text-xs font-semibold text-white/40"
                        >
                          Requested
                        </button>
                      ) : (
                        <button
                          type="button"
                          data-testid="request-button"
                          disabled={requesting === result.tmdb_id}
                          onClick={() => request(result)}
                          title={result.request?.detail ?? undefined}
                          className="flex shrink-0 items-center gap-1 rounded-full bg-white px-3 py-1.5 text-xs font-semibold text-black disabled:opacity-50"
                        >
                          <Plus size={14} /> {result.request?.status === "failed" ? "Try again" : result.request?.status === "pending" ? "Send request" : "Request title"}
                        </button>
                      )}
                    </div>
                  ))}
                </>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}
