"use client";

// The Live TV section: whether Live TV is set up, a "Refresh Guide" button
// (with the dot loader while it works and a summary afterwards), and a card
// per channel showing its number, name, group, and what's on now and next.
// Picking a card plays the channel in the LivePlayer above the list.

import { motion } from "framer-motion";
import { useState } from "react";
import { AlertTriangle, CheckCircle2, RefreshCw, Tv } from "lucide-react";
import { DotLoader } from "@/components/ui/dot-loader";
import type { GuideEntry, LiveChannel, LiveChannelList, LiveTvRefreshSummary } from "@/lib/api";
import { orbitFrames } from "@/lib/loader-frames";
import { cn } from "@/lib/utils";

// "18:30", in your own time zone (the backend sends UTC).
const clock = (iso: string) => new Date(iso).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });

type Props = {
  list: LiveChannelList | null;
  loadError: string | null;
  refreshing: boolean;
  refreshResult: LiveTvRefreshSummary | null;
  refreshError: string | null;
  playingId: number | null;
  onRefresh: () => void;
  onPlay: (channel: LiveChannel) => void;
};

export function LiveTvSection({
  list,
  loadError,
  refreshing,
  refreshResult,
  refreshError,
  playingId,
  onRefresh,
  onPlay,
}: Props) {
  const channels = list?.channels ?? [];

  return (
    <section id="livetv" className="space-y-6" aria-label="Live TV">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <h2 className="text-2xl font-bold tracking-tight text-white">Live TV</h2>
        {list && (
          <span data-testid="livetv-status" className="text-sm text-white/40">
            {list.m3u_configured
              ? `${channels.length} channel${channels.length === 1 ? "" : "s"} · guide ${list.xmltv_configured ? "on" : "not set up"}`
              : "Not set up"}
          </span>
        )}
      </div>

      <div className="flex items-center gap-4">
        <button
          type="button"
          onClick={onRefresh}
          disabled={refreshing}
          className={cn(
            "flex items-center gap-2 rounded-full px-5 py-2.5 text-sm font-semibold transition",
            "bg-white text-black hover:scale-105 focus-visible:ring-2 focus-visible:ring-accent focus-visible:outline-none",
            "disabled:cursor-wait disabled:bg-white/20 disabled:text-white/70 disabled:hover:scale-100",
          )}
        >
          <RefreshCw size={16} className={cn(refreshing && "animate-spin")} />
          {refreshing ? "Refreshing…" : "Refresh Guide"}
        </button>
        {refreshing && (
          <span className="flex items-center gap-3 text-sm text-white/60" aria-live="polite">
            <DotLoader frames={orbitFrames} duration={70} data-testid="livetv-loader" />
            Loading channels and guide…
          </span>
        )}
      </div>

      {refreshError && (
        <p role="alert" className="flex items-center gap-2 text-sm text-rose-300">
          <AlertTriangle size={16} /> Refresh failed: {refreshError}
        </p>
      )}
      {refreshResult && !refreshing && <RefreshSummary result={refreshResult} />}
      {loadError && <p className="text-rose-300">Couldn&apos;t load the channels: {loadError}</p>}

      {list && !list.m3u_configured && (
        <p className="rounded-xl bg-surface p-4 text-sm text-white/60 ring-1 ring-white/10">
          Live TV isn&apos;t set up yet. Add your channel playlist (<code>LIVE_TV_M3U_URL</code>) and, optionally, a
          guide (<code>LIVE_TV_XMLTV_URL</code>) to the <code>.env</code> file, restart the backend, then press Refresh
          Guide. The steps are in <code>livetv/README.md</code>.
        </p>
      )}
      {list?.m3u_configured && channels.length === 0 && (
        <p className="text-white/50">No channels yet. Press Refresh Guide to load them.</p>
      )}

      {channels.length > 0 && (
        <div data-testid="channel-list" className="grid grid-cols-1 gap-6 sm:grid-cols-2 lg:grid-cols-3">
          {channels.map((channel) => (
            <ChannelCard
              key={channel.id}
              channel={channel}
              isPlaying={channel.id === playingId}
              onPlay={() => onPlay(channel)}
            />
          ))}
        </div>
      )}
    </section>
  );
}

function RefreshSummary({ result }: { result: LiveTvRefreshSummary }) {
  const ok = result.status === "ok";
  return (
    <div role="status" className="space-y-2 rounded-xl bg-surface p-3 text-sm text-white/80 ring-1 ring-white/10">
      <p className="flex items-center gap-2">
        {ok ? <CheckCircle2 size={16} className="text-emerald-300" /> : <AlertTriangle size={16} className="text-amber-300" />}
        {result.status === "not_configured"
          ? "Live TV isn't set up yet."
          : `${result.channels_count} channel${result.channels_count === 1 ? "" : "s"} and ${result.guide_entries_count} guide entr${result.guide_entries_count === 1 ? "y" : "ies"} loaded.`}
      </p>
      {[...result.errors.map((text) => ({ text, error: true })), ...result.warnings.map((text) => ({ text, error: false }))].map(
        ({ text, error }, index) => (
          <p key={index} className={cn("flex gap-2", error ? "text-rose-300" : "text-amber-300")}>
            <AlertTriangle size={14} className="mt-0.5 shrink-0" />
            <span>{text}</span>
          </p>
        ),
      )}
    </div>
  );
}

function Programme({ label, entry }: { label: string; entry: GuideEntry | null }) {
  return (
    <p className="truncate text-sm">
      <span className="mr-2 text-xs font-semibold tracking-widest text-white/40 uppercase">{label}</span>
      {entry ? (
        <span className="text-white/80" title={entry.description ?? undefined}>
          {clock(entry.start_time)} {entry.title}
        </span>
      ) : (
        <span className="text-white/30">No guide info</span>
      )}
    </p>
  );
}

// The channel's logo, or a TV icon if it has none or it fails to load.
function ChannelLogo({ url }: { url: string | null }) {
  const [failed, setFailed] = useState(false);
  return (
    <span className="flex h-12 w-12 shrink-0 items-center justify-center overflow-hidden rounded-xl bg-black/40 text-white/50">
      {url && !failed ? (
        // A plain <img>: logos come from your provider's own addresses.
        // eslint-disable-next-line @next/next/no-img-element
        <img
          src={url}
          alt=""
          referrerPolicy="no-referrer"
          className="h-full w-full object-contain"
          onError={() => setFailed(true)}
        />
      ) : (
        <Tv size={22} />
      )}
    </span>
  );
}

function ChannelCard({ channel, isPlaying, onPlay }: { channel: LiveChannel; isPlaying: boolean; onPlay: () => void }) {
  return (
    <motion.button
      type="button"
      onClick={onPlay}
      aria-label={`Watch ${channel.name}`}
      aria-pressed={isPlaying}
      data-testid="channel-card"
      whileHover={{ scale: 1.04, y: -3 }}
      whileFocus={{ scale: 1.04, y: -3 }}
      whileTap={{ scale: 0.98 }}
      transition={{ type: "spring", stiffness: 350, damping: 25 }}
      className={cn(
        "w-full space-y-3 rounded-2xl bg-surface p-4 text-left outline-none ring-1 ring-white/10",
        "shadow-xl shadow-black/40 hover:shadow-2xl focus-visible:ring-2 focus-visible:ring-white/80",
        isPlaying && "ring-2 ring-accent",
      )}
    >
      <div className="flex items-center gap-3">
        <ChannelLogo url={channel.logo_url} />
        <div className="min-w-0">
          <p className="truncate font-semibold text-white">
            {channel.channel_number != null && <span className="mr-2 text-white/40">{channel.channel_number}</span>}
            {channel.name}
          </p>
          {channel.group_title && <p className="truncate text-xs text-white/40">{channel.group_title}</p>}
        </div>
      </div>
      <div className="space-y-1">
        <Programme label="Now" entry={channel.now} />
        <Programme label="Next" entry={channel.next} />
      </div>
    </motion.button>
  );
}
