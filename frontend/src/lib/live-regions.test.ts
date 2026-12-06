import { describe, expect, it } from "vitest";
import { nextLiveChannel } from "@/lib/live-regions";
import type { LiveChannel } from "@/lib/api";

function ch(id: number, name = `Ch ${id}`): LiveChannel {
  return {
    id,
    name,
    channel_number: id,
    group_title: null,
    logo_url: null,
    tvg_id: null,
    is_hls: true,
    now: null,
    next: null,
  };
}

describe("nextLiveChannel", () => {
  const list = [ch(1, "One"), ch(2, "Two"), ch(3, "Three")];

  it("returns the following channel and wraps", () => {
    expect(nextLiveChannel(list, 1)?.id).toBe(2);
    expect(nextLiveChannel(list, 3)?.id).toBe(1);
  });

  it("skips avoided channels", () => {
    expect(nextLiveChannel(list, 1, new Set([2]))?.id).toBe(3);
    expect(nextLiveChannel(list, 1, new Set([2, 3]))).toBeNull();
  });

  it("returns null for a single channel", () => {
    expect(nextLiveChannel([ch(9)], 9)).toBeNull();
  });
});
