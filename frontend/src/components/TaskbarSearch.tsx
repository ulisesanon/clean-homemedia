"use client";

// Search in the top bar. The bar only holds a search icon (always the same
// size), so the bar never grows and fits on a phone. Pressing it (or "/"
// on a keyboard) opens the search in a panel under the bar: titles in your
// library, and titles you don't have yet with a "Request title" button
// (see SearchBar).

import { Search } from "lucide-react";
import { useEffect, useId, useRef, useState } from "react";
import { SearchBar } from "@/components/SearchBar";
import type { LibraryHit } from "@/lib/api";
import { cn } from "@/lib/utils";

type Props = { onOpenLibraryHit: (hit: LibraryHit) => void };

export function TaskbarSearch({ onOpenLibraryHit }: Props) {
  const [open, setOpen] = useState(false);
  const panelId = useId();
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape" && open) {
        setOpen(false);
        button.current?.focus();
        return;
      }
      // "/" opens search, unless you're typing somewhere already.
      const target = event.target as HTMLElement | null;
      const typing = target?.closest("input, textarea, select, [contenteditable='true']");
      if (event.key === "/" && !open && !typing) {
        event.preventDefault();
        setOpen(true);
      }
    };
    // Close when clicking outside the panel and the button.
    const onPointer = (event: MouseEvent) => {
      const inside = panel.current?.contains(event.target as Node) || button.current?.contains(event.target as Node);
      if (open && !inside) setOpen(false);
    };
    document.addEventListener("keydown", onKey);
    document.addEventListener("mousedown", onPointer);
    return () => {
      document.removeEventListener("keydown", onKey);
      document.removeEventListener("mousedown", onPointer);
    };
  }, [open]);

  return (
    <>
      <button
        ref={button}
        type="button"
        aria-label="Search"
        aria-expanded={open}
        aria-controls={panelId}
        data-testid="search-open"
        onClick={() => setOpen((o) => !o)}
        className={cn(
          "group relative cursor-pointer rounded-full px-2 py-2 text-white/60 transition-colors outline-none min-[400px]:px-2.5 sm:px-3",
          "hover:text-white focus-visible:ring-2 focus-visible:ring-white",
          open && "bg-white/10 text-white",
        )}
      >
        <Search size={18} strokeWidth={2.5} aria-hidden />
        <span
          aria-hidden
          className={cn(
            "pointer-events-none absolute top-full left-1/2 z-10 mt-2 -translate-x-1/2",
            "rounded-full bg-field px-2.5 py-1 text-xs font-semibold whitespace-nowrap text-white",
            "opacity-0 shadow-lg shadow-black/40 ring-1 ring-line transition-opacity",
            !open && "group-hover:opacity-100 group-focus-visible:opacity-100",
          )}
        >
          Search
        </span>
      </button>
      {open && (
        // Anchored just below the fixed bar and never wider than the screen (16px gutter
        // each side), so nothing is pushed off-screen on a phone.
        <div
          ref={panel}
          id={panelId}
          role="dialog"
          aria-label="Search"
          className="absolute top-full left-1/2 z-50 mt-2 w-[min(36rem,calc(100vw-2rem))] -translate-x-1/2 rounded-3xl bg-field p-3 shadow-2xl shadow-black/60 ring-1 ring-line"
        >
          <SearchBar
            autoFocus
            onOpenLibraryHit={(hit) => {
              setOpen(false);
              onOpenLibraryHit(hit);
            }}
          />
        </div>
      )}
    </>
  );
}
