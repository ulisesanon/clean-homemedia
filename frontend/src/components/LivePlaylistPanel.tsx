"use client";

// Adding the channel playlist (an M3U file from an IPTV provider) on the Live
// TV page, for administrators: paste its link, or pick the file from this
// computer. The backend checks it has channels before using it, so a wrong
// link or file changes nothing. A playlist added here replaces the .env
// file's LIVE_TV_M3U_URL; "Remove" goes back to that.

import { type FormEvent, useEffect, useRef, useState } from "react";
import { ActionButton } from "@/components/ActionButton";
import {
  getLivePlaylist,
  type LivePlaylistInfo,
  type LiveTvRefreshSummary,
  removeLivePlaylist,
  setLivePlaylistUrl,
  uploadLivePlaylist,
} from "@/lib/api";
import { plainError } from "@/lib/utils";

const MAX_FILE_MB = 50;

const errorText = (err: unknown) => plainError(err) || "Something went wrong.";

// One line saying where the channels come from now.
export function describeSource(info: LivePlaylistInfo): string {
  switch (info.origin) {
    case "file":
      return `Uploaded file: ${info.file_name ?? "playlist"}`;
    case "url":
      return `Link: ${info.address ?? "web address"}`;
    case "env":
      return `From the .env file: ${info.address ?? "LIVE_TV_M3U_URL"}`;
    default:
      return "No playlist yet";
  }
}

// What happened, in a sentence (the summary comes from the backend's refresh).
export function describeResult(summary: LiveTvRefreshSummary): string {
  const channels = `${summary.channels_count} channel${summary.channels_count === 1 ? "" : "s"}`;
  const problems = summary.errors.length + summary.warnings.length;
  return `Playlist saved: ${channels} ready.${problems ? ` ${problems} note${problems === 1 ? "" : "s"} below.` : ""}`;
}

type Props = {
  configured: boolean; // channels already come from somewhere
  onChanged: () => void; // reload the channel list
};

export function LivePlaylistPanel({ configured, onChanged }: Props) {
  const [info, setInfo] = useState<LivePlaylistInfo | null>(null);
  const [open, setOpen] = useState(!configured);
  const [mode, setMode] = useState<"link" | "file">("link");
  const [url, setUrl] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [result, setResult] = useState<LiveTvRefreshSummary | null>(null);
  const fileInput = useRef<HTMLInputElement>(null);

  useEffect(() => {
    getLivePlaylist()
      .then(setInfo)
      .catch((err: unknown) => setError(errorText(err)));
  }, []);

  const run = async (action: () => Promise<LiveTvRefreshSummary>) => {
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const summary = await action();
      setResult(summary);
      setUrl("");
      setOpen(false);
      setInfo(await getLivePlaylist());
      onChanged();
    } catch (err) {
      setError(errorText(err));
    } finally {
      setBusy(false);
      if (fileInput.current) fileInput.current.value = "";
    }
  };

  const submitLink = (event: FormEvent) => {
    event.preventDefault();
    if (url.trim()) void run(() => setLivePlaylistUrl(url.trim()));
  };

  const pickFile = (file: File | undefined) => {
    if (!file) return;
    if (file.size > MAX_FILE_MB * 1024 * 1024) {
      setError(`That file is larger than ${MAX_FILE_MB} MB.`);
      return;
    }
    void run(() => uploadLivePlaylist(file));
  };

  const tab = (value: "link" | "file", label: string) => (
    <button
      type="button"
      role="tab"
      aria-selected={mode === value}
      onClick={() => setMode(value)}
      className={
        mode === value
          ? "rounded-full bg-white/15 px-3 py-1 text-sm font-semibold text-white"
          : "rounded-full px-3 py-1 text-sm text-white/55 hover:text-white"
      }
    >
      {label}
    </button>
  );

  return (
    <div className="space-y-3 rounded-xl bg-surface p-4 text-sm ring-1 ring-white/10" data-testid="livetv-playlist">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <p className="font-semibold text-white">Channel playlist</p>
          <p className="text-white/55" data-testid="livetv-playlist-source">
            {info ? describeSource(info) : "…"}
          </p>
        </div>
        <div className="flex gap-2">
          {info && (info.origin === "url" || info.origin === "file") && (
            <button
              type="button"
              disabled={busy}
              onClick={() => {
                if (window.confirm("Remove this playlist? Its channels disappear from Live TV.")) {
                  void run(removeLivePlaylist);
                }
              }}
              className="rounded-full px-3 py-1.5 text-white/60 ring-1 ring-white/15 hover:text-white disabled:opacity-50"
            >
              Remove
            </button>
          )}
          <button
            type="button"
            onClick={() => setOpen(!open)}
            aria-expanded={open}
            className="rounded-full px-3 py-1.5 text-white ring-1 ring-white/25 hover:bg-white/10"
          >
            {open ? "Close" : configured ? "Change" : "Add playlist"}
          </button>
        </div>
      </div>

      {open && (
        <div className="space-y-3 border-t border-white/10 pt-3">
          <p className="text-white/60">
            Your IPTV provider gives you an M3U playlist, either as a link (often ending in <code>.m3u</code> or
            containing <code>get.php</code>) or as a file. Add it here and its channels appear in the guide below.
          </p>
          <div role="tablist" aria-label="How to add the playlist" className="flex gap-1">
            {tab("link", "Paste a link")}
            {tab("file", "Upload a file")}
          </div>
          {mode === "link" ? (
            <form onSubmit={submitLink} className="flex flex-wrap gap-2">
              <input
                type="url"
                required
                value={url}
                onChange={(e) => setUrl(e.target.value)}
                placeholder="https://your-provider.example/playlist.m3u"
                aria-label="Playlist link"
                autoComplete="off"
                spellCheck={false}
                className="min-w-0 flex-1 rounded-full bg-black/30 px-4 py-2.5 text-white ring-1 ring-white/15 outline-none focus:ring-white/40"
              />
              <ActionButton type="submit" disabled={busy || !url.trim()}>
                {busy ? "Loading channels…" : "Use this link"}
              </ActionButton>
            </form>
          ) : (
            <div className="flex flex-wrap items-center gap-3">
              <input
                ref={fileInput}
                type="file"
                accept=".m3u,.m3u8,audio/x-mpegurl,application/vnd.apple.mpegurl,text/plain"
                aria-label="Playlist file"
                disabled={busy}
                onChange={(e) => pickFile(e.target.files?.[0])}
                className="text-white/70 file:mr-3 file:rounded-full file:border-0 file:bg-white file:px-4 file:py-2 file:font-semibold file:text-black"
              />
              {busy && <span className="text-white/55">Loading channels…</span>}
            </div>
          )}
          <p className="text-xs text-white/40">
            The link is kept on your server and never shown in full, because IPTV links usually contain your
            account&apos;s login. Links to devices on your home network are refused for safety (see
            <code> livetv/README.md</code>).
          </p>
        </div>
      )}

      {error && (
        <p role="alert" className="text-rose-300">
          {error}
        </p>
      )}
      {result && (
        <div role="status" className="space-y-1">
          <p className="text-emerald-300">{describeResult(result)}</p>
          {[...result.errors, ...result.warnings].slice(0, 5).map((note) => (
            <p key={note} className="text-xs text-white/50">
              {note}
            </p>
          ))}
        </div>
      )}
    </div>
  );
}
