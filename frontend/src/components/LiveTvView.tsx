"use client";

// The Live TV section: a guide with a preview window (see TvGuide). Picking
// a program shows it in the preview; "Play channel" plays it in the
// LivePlayer above. There's no Refresh button: the backend reloads the
// channels and guide by itself (at start, then every GUIDE_REFRESH_SECONDS: an hour by default).
// Until channels exist, a sample guide shows what it will look like.

import { TvGuide } from "@/components/TvGuide";
import type { GuideEntry, LiveChannel, LiveChannelList } from "@/lib/api";
import { type GuideBlock, type GuideRow, sampleGuide, sampleGuideMarks } from "@/lib/samples";

const HALF_HOUR_MS = 30 * 60 * 1000;

// "6:30 PM", in your own time zone (the backend sends UTC).
const clock = (value: string | number) =>
  new Date(value).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });

const minutesBetween = (from: number, to: number) => Math.max(0, Math.round((to - from) / 60_000));

function block(channel: LiveChannel, key: string, entry: GuideEntry, start: number, fallbackBlurb: string): GuideBlock {
  const begins = Math.max(new Date(entry.start_time).getTime(), start);
  return {
    id: `${channel.id}-${key}`,
    title: entry.title,
    startLabel: clock(entry.start_time),
    minutes: minutesBetween(begins, new Date(entry.end_time).getTime()) || 30,
    poster: "",
    blurb: entry.description ?? fallbackBlurb,
  };
}

// The guide rows for real channels, on a clock starting at the last half hour.
export function guideRows(channels: LiveChannel[], now = Date.now()): { rows: GuideRow[]; marks: string[] } {
  const start = Math.floor(now / HALF_HOUR_MS) * HALF_HOUR_MS;
  const marks = Array.from({ length: 5 }, (_, i) => clock(start + i * HALF_HOUR_MS));
  const rows = channels.map((channel) => {
    const blocks: GuideBlock[] = [];
    if (channel.now) blocks.push(block(channel, "now", channel.now, start, channel.group_title ? `${channel.group_title} · on now` : "On now"));
    if (channel.next) blocks.push(block(channel, "next", channel.next, start, "Up next"));
    if (blocks.length === 0) {
      blocks.push({
        id: `${channel.id}-none`,
        title: channel.name,
        startLabel: "Now",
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
};

export function LiveTvView({ list, loadError, playingId, onPlay }: Props) {
  const channels = list?.channels ?? [];
  const real = channels.length > 0 ? guideRows(channels) : null;

  return (
    <section id="livetv" className="space-y-6" aria-label="Live TV">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h2 className="text-4xl font-bold tracking-tight text-balance text-white">Live TV</h2>
        {list && (
          <span data-testid="livetv-status" className="text-sm text-white/45">
            {list.m3u_configured
              ? `${channels.length} channel${channels.length === 1 ? "" : "s"} · guide ${list.xmltv_configured ? "on" : "not set up"} · updates by itself`
              : "Not set up"}
          </span>
        )}
      </div>

      {loadError && <p className="text-rose-300">Couldn&apos;t load the channels: {loadError}</p>}

      {list && !list.m3u_configured && (
        <p className="rounded-xl bg-surface p-4 text-sm text-white/60 ring-1 ring-white/10">
          Live TV isn&apos;t set up yet. Add your channel playlist (<code>LIVE_TV_M3U_URL</code>) and, optionally, a
          guide (<code>LIVE_TV_XMLTV_URL</code>) to the <code>.env</code> file and restart the backend: the channels
          load by themselves. The steps are in <code>livetv/README.md</code>.
        </p>
      )}
      {list?.m3u_configured && channels.length === 0 && (
        <p className="text-white/50">No channels yet. They load by themselves a moment after the backend starts.</p>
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
        list && (
          <div className="space-y-4" data-testid="sample-guide">
            <p className="text-sm text-white/50">Sample guide: this is how your channels will look.</p>
            <TvGuide rows={sampleGuide} marks={sampleGuideMarks} playingId={null} />
          </div>
        )
      )}
    </section>
  );
}
