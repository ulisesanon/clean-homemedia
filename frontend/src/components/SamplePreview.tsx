"use client";

// What a sample poster opens: its picture and a note. Samples only fill the
// shelves until your own videos appear, so there's nothing to play: no
// stream starts and no watch progress is saved.

import { Info, X } from "lucide-react";
import type { SamplePoster } from "@/lib/samples";
import { usePanelFocus } from "@/lib/usePanelFocus";

type Props = { sample: SamplePoster; onClose: () => void };

export function SamplePreview({ sample, onClose }: Props) {
  const panel = usePanelFocus<HTMLElement>({ focusKey: sample.id, onClose });
  return (
    <section
      {...panel}
      aria-label={`Sample: ${sample.title}`}
      data-testid="sample-preview"
      className="grid gap-6 rounded-3xl bg-field/80 p-6 ring-1 ring-line outline-none sm:grid-cols-[minmax(0,1.4fr)_minmax(14rem,1fr)]"
    >
      {/* eslint-disable-next-line @next/next/no-img-element */}
      <img src={sample.poster} alt="" className="aspect-video w-full rounded-2xl object-cover" />
      <div className="space-y-3">
        <div className="flex items-start justify-between gap-3">
          <div>
            <p className="text-xs font-semibold tracking-widest text-white/60 uppercase">Sample poster</p>
            <h2 className="text-3xl font-bold tracking-tight text-balance text-white">{sample.title}</h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close"
            className="rounded-full p-2 text-white/60 outline-none hover:bg-white/10 hover:text-white focus-visible:ring-2 focus-visible:ring-white"
          >
            <X size={18} aria-hidden />
          </button>
        </div>
        <p className="text-sm text-white/55 tabular-nums">{sample.detail}</p>
        <p className="flex gap-2 text-sm text-pretty text-white/60">
          <Info size={16} className="mt-0.5 shrink-0" aria-hidden />
          This is a preview picture, not a video. Put videos in your media folder: they appear here by themselves within
          seconds.
        </p>
      </div>
    </section>
  );
}
