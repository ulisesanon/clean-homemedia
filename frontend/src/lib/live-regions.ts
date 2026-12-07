// Guess a channel's region from its M3U group (and name as a fallback).
// Playlists label groups differently; this is a best-effort map for filtering.

import type { LiveChannel } from "@/lib/api";

export type LiveRegion =
  | "all"
  | "north_america"
  | "latin_america"
  | "europe"
  | "asia"
  | "middle_east"
  | "africa"
  | "oceania"
  | "other";

export const LIVE_REGIONS: { id: LiveRegion; label: string }[] = [
  { id: "all", label: "All regions" },
  { id: "north_america", label: "North America" },
  { id: "latin_america", label: "Latin America" },
  { id: "europe", label: "Europe" },
  { id: "asia", label: "Asia" },
  { id: "middle_east", label: "Middle East" },
  { id: "africa", label: "Africa" },
  { id: "oceania", label: "Oceania" },
  { id: "other", label: "Other / ungrouped" },
];

// Longer / more specific keys first where needed (e.g. "north macedonia" before "north").
const REGION_KEYS: { region: Exclude<LiveRegion, "all" | "other">; keys: string[] }[] = [
  {
    region: "north_america",
    keys: [
      "united states",
      "usa",
      "us:",
      "u.s.",
      "canada",
      "ca:",
      "north america",
      "caribbean",
    ],
  },
  {
    region: "latin_america",
    keys: [
      "latin america",
      "south america",
      "mexico",
      "argentina",
      "brazil",
      "brasil",
      "chile",
      "colombia",
      "peru",
      "venezuela",
      "ecuador",
      "uruguay",
      "paraguay",
      "bolivia",
      "guatemala",
      "honduras",
      "nicaragua",
      "costa rica",
      "panama",
      "cuba",
      "dominican",
      "puerto rico",
      "el salvador",
    ],
  },
  {
    region: "europe",
    keys: [
      "europe",
      "united kingdom",
      "uk",
      "england",
      "scotland",
      "wales",
      "ireland",
      "germany",
      "deutschland",
      "france",
      "italy",
      "italia",
      "spain",
      "españa",
      "portugal",
      "netherlands",
      "holland",
      "belgium",
      "switzerland",
      "austria",
      "sweden",
      "norway",
      "denmark",
      "finland",
      "poland",
      "czech",
      "slovakia",
      "hungary",
      "romania",
      "bulgaria",
      "greece",
      "croatia",
      "serbia",
      "slovenia",
      "bosnia",
      "albania",
      "north macedonia",
      "macedonia",
      "kosovo",
      "montenegro",
      "ukraine",
      "belarus",
      "russia",
      "russian",
      "baltic",
      "estonia",
      "latvia",
      "lithuania",
      "iceland",
      "luxembourg",
      "malta",
      "cyprus",
      "moldova",
    ],
  },
  {
    region: "asia",
    keys: [
      "asia",
      "india",
      "pakistan",
      "bangladesh",
      "china",
      "hong kong",
      "taiwan",
      "japan",
      "日本",
      "korea",
      "south korea",
      "north korea",
      "mongolia",
      "thailand",
      "vietnam",
      "indonesia",
      "malaysia",
      "singapore",
      "philippines",
      "cambodia",
      "laos",
      "myanmar",
      "sri lanka",
      "nepal",
      "kazakhstan",
      "uzbekistan",
      "azerbaijan",
      "georgia",
      "armenia",
    ],
  },
  {
    region: "middle_east",
    keys: [
      "middle east",
      "united arab emirates",
      "uae",
      "saudi",
      "qatar",
      "kuwait",
      "bahrain",
      "oman",
      "iraq",
      "iran",
      "israel",
      "palestine",
      "jordan",
      "lebanon",
      "syria",
      "yemen",
      "turkey",
      "türkiye",
      "egypt",
    ],
  },
  {
    region: "africa",
    keys: [
      "africa",
      "nigeria",
      "south africa",
      "kenya",
      "ghana",
      "ethiopia",
      "morocco",
      "algeria",
      "tunisia",
      "libya",
      "sudan",
      "somalia",
      "tanzania",
      "uganda",
      "senegal",
      "ivory coast",
      "cameroon",
    ],
  },
  {
    region: "oceania",
    keys: ["oceania", "australia", "new zealand", "nz", "fiji", "papua"],
  },
];

// Short Latin keys ("uk", "us", "nz") must be whole words, or "uk" matched
// inside "Fukushima". Longer keys and other scripts (日本) match anywhere.
const SHORT_KEY = /^[a-z]{1,3}$/;
const matchers = REGION_KEYS.map(({ region, keys }) => {
  const short = keys.filter((key) => SHORT_KEY.test(key));
  const words = short.length ? new RegExp(`(^|[^\\p{L}\\p{N}])(${short.join("|")})($|[^\\p{L}\\p{N}])`, "u") : null;
  const anywhere = keys.filter((key) => !SHORT_KEY.test(key));
  return { region, test: (text: string) => Boolean(words?.test(text)) || anywhere.some((key) => text.includes(key)) };
});

function regionIn(text: string): Exclude<LiveRegion, "all"> | null {
  if (!text.trim()) return null;
  return matchers.find((matcher) => matcher.test(text))?.region ?? null;
}

// The group decides first; the channel's name only when the group says
// nothing (a "Mexico" group's "USA Network" is Latin American) (CodeRabbit).
export function regionForChannel(channel: LiveChannel): Exclude<LiveRegion, "all"> {
  return regionIn((channel.group_title ?? "").toLowerCase()) ?? regionIn(channel.name.toLowerCase()) ?? "other";
}

export function filterChannelsByRegion(channels: LiveChannel[], region: LiveRegion): LiveChannel[] {
  if (region === "all") return channels;
  return channels.filter((channel) => regionForChannel(channel) === region);
}

/** The next channel after `currentId` in list order (wraps). Skips ids in `avoid`. */
export function nextLiveChannel(
  channels: LiveChannel[],
  currentId: number,
  avoid?: ReadonlySet<number>,
): LiveChannel | null {
  if (channels.length === 0) return null;
  const start = channels.findIndex((c) => c.id === currentId);
  const from = start >= 0 ? start : -1;
  for (let step = 1; step <= channels.length; step++) {
    const channel = channels[(from + step) % channels.length];
    if (channel.id === currentId) continue;
    if (avoid?.has(channel.id)) continue;
    return channel;
  }
  return null;
}

export function regionCounts(channels: LiveChannel[]): Record<LiveRegion, number> {
  const counts = Object.fromEntries(LIVE_REGIONS.map((r) => [r.id, 0])) as Record<LiveRegion, number>;
  counts.all = channels.length;
  for (const channel of channels) {
    counts[regionForChannel(channel)] += 1;
  }
  return counts;
}
