import { describe, expect, it } from "vitest";
import { describeResult, describeSource } from "@/components/LivePlaylistPanel";
import type { LivePlaylistInfo, LiveTvRefreshSummary } from "@/lib/api";

const info = (fields: Partial<LivePlaylistInfo>): LivePlaylistInfo => ({
  origin: "none",
  address: null,
  file_name: null,
  updated_at: null,
  env_configured: false,
  ...fields,
});

const summary = (fields: Partial<LiveTvRefreshSummary>): LiveTvRefreshSummary => ({
  status: "ok",
  m3u_configured: true,
  xmltv_configured: false,
  channels_count: 0,
  guide_entries_count: 0,
  warnings: [],
  errors: [],
  ...fields,
});

describe("describeSource", () => {
  it("names where the channels come from", () => {
    expect(describeSource(info({}))).toBe("No playlist yet");
    expect(describeSource(info({ origin: "file", file_name: "tv.m3u" }))).toBe("Uploaded file: tv.m3u");
    expect(describeSource(info({ origin: "url", address: "https://p.example/get.php?…" }))).toBe(
      "Link: https://p.example/get.php?…",
    );
    expect(describeSource(info({ origin: "env", address: "/livetv/sample.m3u" }))).toBe(
      "From the .env file: /livetv/sample.m3u",
    );
  });
});

describe("describeResult", () => {
  it("counts channels and notes", () => {
    expect(describeResult(summary({ channels_count: 1 }))).toBe("Playlist saved: 1 channel ready.");
    expect(describeResult(summary({ channels_count: 240, warnings: ["No programme guide"] }))).toBe(
      "Playlist saved: 240 channels ready. 1 note below.",
    );
  });
});
