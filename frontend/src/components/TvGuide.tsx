"use client";

// A living-room guide: a preview window for the program you highlight, then
// channel rows laid out on a clock. Picking a channel or program starts the
// live feed right away (preview updates too).

import { Play, Tv } from "lucide-react";
import { useState } from "react";
import { ActionButton } from "@/components/ActionButton";
import type { GuideBlock, GuideRow } from "@/lib/samples";
import { cn } from "@/lib/utils";

type Props = {
  rows: GuideRow[];
  marks: string[]; // the clock along the top, one per half hour
  playingId: string | null;
  onPlay?: (rowId: string) => void; // missing for the sample guide: nothing to play
};

const REM_PER_HALF_HOUR = 8;
const remForMinutes = (minutes: number) => `${(minutes / 30) * REM_PER_HALF_HOUR}rem`;

export function TvGuide({ rows, marks, playingId, onPlay }: Props) {
  const [selectedId, setSelectedId] = useState(rows[0]?.blocks[0]?.id ?? "");
  const all = rows.flatMap((row) => row.blocks.map((block) => ({ row, block })));
  const selected = all.find((entry) => entry.block.id === selectedId) ?? all[0] ?? null;

  if (!selected) return null;
  const picture = selected.block.poster || selected.row.logo || "";
  const timelineMinutes = all.reduce(
    (end, { block }) => Math.max(end, block.offsetMinutes + block.minutes),
    marks.length * 30,
  );

  return (
    <div className="space-y-6">
      <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1.5fr)_minmax(16rem,0.7fr)]">
        <div className="stage overflow-hidden rounded-3xl bg-black shadow-2xl shadow-black/40 ring-1 ring-line">
          {picture ? (
            // A plain <img>: sample pictures are local; logos come from your provider.
            // eslint-disable-next-line @next/next/no-img-element
            <img
              src={picture}
              alt=""
              referrerPolicy="no-referrer"
              className={cn("aspect-video w-full", selected.block.poster ? "object-cover" : "bg-poster object-contain p-10")}
            />
          ) : (
            <div className="flex aspect-video items-end bg-poster p-6">
              <p className="flex items-center gap-3 text-2xl font-semibold text-white">
                <Tv size={28} className="text-white/40" aria-hidden /> {selected.block.title}
              </p>
            </div>
          )}
        </div>
        <div className="space-y-3" data-testid="guide-preview">
          <p className="text-xs font-semibold tracking-widest text-white/40 uppercase">Preview</p>
          <h3 className="text-3xl font-bold tracking-tight text-balance text-white">{selected.block.title}</h3>
          <p className="text-sm text-white/70 tabular-nums">
            {selected.row.number} {selected.row.name}
          </p>
          <p className="text-sm text-white/55 tabular-nums">
            {selected.block.startLabel} · {Math.ceil(selected.block.minutes)} min
          </p>
          {selected.block.blurb && <p className="text-sm text-pretty text-white/60">{selected.block.blurb}</p>}
          {onPlay && selected.row.id !== playingId && (
            <ActionButton data-testid="play-channel" onClick={() => onPlay(selected.row.id)}>
              <Play size={16} aria-hidden /> Play channel
            </ActionButton>
          )}
          {onPlay && selected.row.id === playingId && (
            <p className="text-sm font-medium text-white/70" data-testid="playing-channel">
              Playing now
            </p>
          )}
        </div>
      </div>

      <div className="overflow-x-auto pb-2" data-testid="channel-list">
        <div className="space-y-2" style={{ minWidth: `calc(9.25rem + ${remForMinutes(timelineMinutes)})` }}>
          <div className="grid grid-cols-[8.5rem_1fr] gap-3 text-xs text-white/40 tabular-nums">
            <span />
            <div className="flex">
              {marks.map((mark, index) => (
                <span key={index} className="shrink-0" style={{ width: `${REM_PER_HALF_HOUR}rem` }}>
                  {mark}
                </span>
              ))}
            </div>
          </div>
          {rows.map((row) => (
            <div key={row.id} className="grid grid-cols-[8.5rem_1fr] items-stretch gap-3">
              {onPlay ? (
                <button
                  type="button"
                  onClick={() => onPlay(row.id)}
                  aria-label={`Watch ${row.name}`}
                  aria-pressed={row.id === playingId}
                  data-testid="channel-card"
                  className={cn(
                    "flex items-center gap-2 rounded-xl px-2 text-left text-sm outline-none",
                    "hover:bg-white/10 focus-visible:ring-2 focus-visible:ring-white",
                    row.id === playingId ? "text-white" : "text-white/70",
                  )}
                >
                  <span className="w-7 text-white/45 tabular-nums">{row.number}</span>
                  <span className="truncate">{row.name}</span>
                </button>
              ) : (
                <div className="flex items-center gap-2 px-2 text-sm text-white/70">
                  <span className="w-7 text-white/45 tabular-nums">{row.number}</span>
                  <span className="truncate">{row.name}</span>
                </div>
              )}
              <div className="relative h-16">
                {row.blocks.map((block) => (
                  <ProgramBlock
                    key={block.id}
                    block={block}
                    channelName={row.name}
                    selected={block.id === selected.block.id}
                    playing={row.id === playingId}
                    onSelect={() => {
                      setSelectedId(block.id);
                      onPlay?.(row.id);
                    }}
                  />
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function ProgramBlock({
  block,
  channelName,
  selected,
  playing,
  onSelect,
}: {
  block: GuideBlock;
  channelName: string;
  selected: boolean;
  playing: boolean;
  onSelect: () => void;
}) {
  return (
    <button
      type="button"
      onClick={onSelect}
      aria-pressed={selected}
      aria-label={`${block.title} on ${channelName} at ${block.startLabel}`}
      style={{ insetInlineStart: remForMinutes(block.offsetMinutes), width: remForMinutes(block.minutes) }}
      className={cn(
        "absolute top-0 h-full truncate rounded-xl text-left text-sm font-semibold outline-none",
        "focus-visible:z-10 focus-visible:ring-2 focus-visible:ring-white",
        selected || playing ? "bg-white text-black" : "bg-row text-white hover:bg-white/15",
      )}
    >
      <span className="block px-[min(0.75rem,10%)]">
        <span className="block truncate">{block.title}</span>
        <span className={cn("block truncate text-xs font-medium tabular-nums", selected || playing ? "text-black/60" : "text-white/50")}>
          {block.startLabel}
        </span>
      </span>
    </button>
  );
}
