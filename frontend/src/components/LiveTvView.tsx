"use client";

// The Live TV section: a guide with a preview window (see TvGuide). Picking
// a channel or program starts the live feed in the LivePlayer above. The page
// checks for channels and guide data while this tab is open. Until channels
// exist, a sample guide shows what it will look like.

import { LivePlaylistPanel } from "@/components/LivePlaylistPanel";
import { TvGuide } from "@/components/TvGuide";
import type { GuideEntry, LiveChannel, LiveChannelList } from "@/lib/api";
import { filterChannelsByRegion, LIVE_REGIONS, type LiveRegion, regionCounts } from "@/lib/live-regions";
import { type GuideBlock, type GuideRow, sampleGuide, sampleGuideMarks } from "@/lib/samples";
import { useMemo, useState } from "react";

const HALF_HOUR_MS = 30 * 60 * 1000;

// "6:30 PM", in your own time zone (the backend sends UTC).
const clock = (value: string | number) =>
  new Date(value).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

function block(channel: LiveChannel, key: string, entry: GuideEntry, start: number, fallbackBlurb: string): GuideBlock | null {
  const begins = Math.max(new Date(entry.start_time).getTime(), start);
  const ends = new Date(entry.end_time).getTime();
  if (!(ends > begins)) return null;
  return {
    id: `${channel.id}-${key}`,
    title: entry.title,
    startLabel: clock(entry.start_time),
    offsetMinutes: (begins - start) / 60_000,
    minutes: (ends - begins) / 60_000,
    poster: "",
    blurb: entry.description ?? fallbackBlurb,
  };
}

// The guide rows for real channels, on a clock starting at the last half hour.
export function guideRows(channels: LiveChannel[], now = Date.now()): { rows: GuideRow[]; marks: string[] } {
  const start = Math.floor(now / HALF_HOUR_MS) * HALF_HOUR_MS;
  const marks = Array.from({ length: 5 }, (_, i) => clock(start + i * HALF_HOUR_MS));
  const rows = channels.map((channel) => {
    const blocks = [
      channel.now && block(channel, "now", channel.now, start, channel.group_title ? `${channel.group_title} · on now` : "On now"),
      channel.next && block(channel, "next", channel.next, start, "Up next"),
    ].filter((entry) => entry !== null);
    if (blocks.length === 0) {
      blocks.push({
        id: `${channel.id}-none`,
        title: channel.name,
        startLabel: "Now",
        offsetMinutes: 0,
        minutes: 60,
        poster: "",
        blurb: "No guide information for this channel.",
      });
    }
    return {
      id: String(channel.id),
      number: channel.channel_number != null ? String(channel.channel_number) : "—",
      name: channel.name,
      logo: channel.logo_url,
      blocks,
    };
  });
  return { rows, marks };
}

type Props = {
  list: LiveChannelList | null;
  loadError: string | null;
  playingId: number | null;
  onPlay: (channel: LiveChannel) => void;
  isAdmin: boolean; // administrators can add or change the channel playlist here
  onPlaylistChanged: () => void;
};

export function LiveTvView({ list, loadError, playingId, onPlay, isAdmin, onPlaylistChanged }: Props) {
  const channels = list?.channels ?? [];
  const [region, setRegion] = useState<LiveRegion>("all");
  const counts = useMemo(() => regionCounts(channels), [channels]);
  const visible = useMemo(() => filterChannelsByRegion(channels, region), [channels, region]);
  const real = useMemo(() => (visible.length > 0 ? guideRows(visible) : null), [visible]);

  return (
    <section id="livetv" className="space-y-6" aria-label="Live TV">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h2 className="text-4xl font-bold tracking-tight text-balance text-white">Live TV</h2>
        {list && (
          <span data-testid="livetv-status" className="text-sm text-white/60">
            {list.m3u_configured
              ? `${region === "all" ? channels.length : `${visible.length} of ${channels.length}`} channel${
                  (region === "all" ? channels.length : visible.length) === 1 ? "" : "s"
                } · guide ${list.xmltv_configured ? "on" : "not set up"}`
              : "Not set up"}
          </span>
        )}
      </div>

      {loadError && <p className="text-rose-300">Couldn&apos;t load the channels: {loadError}</p>}

      {list && isAdmin && <LivePlaylistPanel configured={list.m3u_configured} onChanged={onPlaylistChanged} />}
      {list && !list.m3u_configured && !isAdmin && (
        <p className="rounded-xl bg-surface p-4 text-sm text-white/60 ring-1 ring-white/10">
          Live TV isn&apos;t set up yet. The administrator can add the channel playlist from their profile (Live TV tab).
        </p>
      )}
      {list?.m3u_configured && channels.length === 0 && (
        <p className="text-white/60">No channels yet. We’ll check again while this tab is open.</p>
      )}

      {channels.length > 0 && (
        <div className="flex flex-wrap items-center gap-3" data-testid="livetv-region-filter">
          <label htmlFor="livetv-region" className="text-sm text-white/55">
            Region
          </label>
          <select
            id="livetv-region"
            value={region}
            onChange={(e) => setRegion(e.target.value as LiveRegion)}
            className="rounded-xl bg-white/5 px-3 py-2 text-sm text-white ring-1 ring-white/10 outline-none focus-visible:ring-2 focus-visible:ring-accent"
          >
            {LIVE_REGIONS.map(({ id, label }) => {
              const count = counts[id];
              if (id !== "all" && count === 0) return null;
              return (
                <option key={id} value={id} className="bg-canvas text-white">
                  {label}
                  {id === "all" ? ` (${channels.length})` : ` (${count})`}
                </option>
              );
            })}
          </select>
        </div>
      )}

      {real && real.rows.length > 0 ? (
        <TvGuide
          rows={real.rows}
          marks={real.marks}
          playingId={playingId != null ? String(playingId) : null}
          onPlay={(rowId) => {
            const channel = channels.find((c) => String(c.id) === rowId);
            if (channel) onPlay(channel);
          }}
        />
      ) : channels.length > 0 && region !== "all" ? (
        <p className="text-white/50">No channels in that region. Try another filter.</p>
      ) : (
        (list || loadError) && channels.length === 0 && (
          <div className="space-y-4" data-testid="sample-guide">
            <p className="text-sm text-white/60">Sample guide: this is how your channels will look.</p>
            <TvGuide rows={sampleGuide} marks={sampleGuideMarks} playingId={null} />
          </div>
        )
      )}
    </section>
  );
}
