"use client";

// The Live TV section: a guide with a preview window (see TvGuide). Picking
// a program shows it in the preview; "Play channel" plays it in the
// LivePlayer above. The page checks for channels and guide data while this tab is open.
// Until channels exist, a sample guide shows what it will look like.

import { LivePlaylistPanel } from "@/components/LivePlaylistPanel";
import { TvGuide } from "@/components/TvGuide";
import type { GuideEntry, LiveChannel, LiveChannelList } from "@/lib/api";
import { type GuideBlock, type GuideRow, sampleGuide, sampleGuideMarks } from "@/lib/samples";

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
  const real = channels.length > 0 ? guideRows(channels) : null;

  return (
    <section id="livetv" className="space-y-6" aria-label="Live TV">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h2 className="text-4xl font-bold tracking-tight text-balance text-white">Live TV</h2>
        {list && (
          <span data-testid="livetv-status" className="text-sm text-white/45">
            {list.m3u_configured
              ? `${channels.length} channel${channels.length === 1 ? "" : "s"} · guide ${list.xmltv_configured ? "on" : "not set up"}`
              : "Not set up"}
          </span>
        )}
      </div>

      {loadError && <p className="text-rose-300">Couldn&apos;t load the channels: {loadError}</p>}

      {list && isAdmin && <LivePlaylistPanel configured={list.m3u_configured} onChanged={onPlaylistChanged} />}
      {list && !list.m3u_configured && !isAdmin && (
        <p className="rounded-xl bg-surface p-4 text-sm text-white/60 ring-1 ring-white/10">
          Live TV isn&apos;t set up yet. An administrator can add the channel playlist on this page.
        </p>
      )}
      {list?.m3u_configured && channels.length === 0 && (
        <p className="text-white/50">No channels yet. We’ll check again while this tab is open.</p>
      )}

      {real ? (
        <TvGuide
          rows={real.rows}
          marks={real.marks}
          playingId={playingId != null ? String(playingId) : null}
          onPlay={(rowId) => {
            const channel = channels.find((c) => String(c.id) === rowId);
            if (channel) onPlay(channel);
          }}
        />
      ) : (
        (list || loadError) && (
          <div className="space-y-4" data-testid="sample-guide">
            <p className="text-sm text-white/50">Sample guide: this is how your channels will look.</p>
            <TvGuide rows={sampleGuide} marks={sampleGuideMarks} playingId={null} />
          </div>
        )
      )}
    </section>
  );
}
