// Stand-in artwork and titles, so the shelves and the guide have something to
// show before there are real videos or channels. They are not in the catalog:
// picking one only shows its poster (no stream starts, no progress is saved).
// The pictures are in public/posters.

export type SamplePoster = {
  id: string;
  title: string;
  poster: string; // a picture in public/, e.g. "/posters/poster-harbor.jpg"
  shape: "wide" | "poster";
  detail: string;
  progress: number; // 0 to 1, for the "Continue Watching" look
};

export type GuideBlock = {
  id: string;
  title: string;
  startLabel: string;
  offsetMinutes: number; // from the first guide clock mark
  minutes: number;
  poster: string; // "" = no picture
  blurb: string;
};

export type GuideRow = {
  id: string;
  number: string;
  name: string;
  logo?: string | null;
  blocks: GuideBlock[];
};

export const sampleContinue: SamplePoster[] = [
  { id: "wide-harbor", title: "Harbor Light", poster: "/posters/wide-harbor.jpg", shape: "wide", detail: "1h 47m", progress: 0.39 },
  { id: "wide-orbit", title: "Quiet Orbit", poster: "/posters/wide-orbit.jpg", shape: "wide", detail: "1h 29m", progress: 0.16 },
];

export const sampleMovies: SamplePoster[] = [
  { id: "harbor", title: "Harbor Light", poster: "/posters/poster-harbor.jpg", shape: "poster", detail: "1h 47m", progress: 0 },
  { id: "ridge", title: "Red Ridge", poster: "/posters/poster-ridge.jpg", shape: "poster", detail: "1h 38m", progress: 0 },
  { id: "kitchen", title: "Sunday Kitchen", poster: "/posters/poster-kitchen.jpg", shape: "poster", detail: "1h 42m", progress: 0 },
  { id: "orbit", title: "Quiet Orbit", poster: "/posters/poster-orbit.jpg", shape: "poster", detail: "1h 29m", progress: 0 },
];

export const sampleShows: SamplePoster[] = [
  { id: "lantern", title: "Paper Lantern", poster: "/posters/poster-lantern.jpg", shape: "poster", detail: "Season 1 · 8 episodes", progress: 0 },
  { id: "signal", title: "Night Signal", poster: "/posters/poster-signal.jpg", shape: "poster", detail: "Season 2 · 10 episodes", progress: 0 },
];

export const sampleGuideMarks = ["7:00", "7:30", "8:00", "8:30", "9:00"];

export const sampleGuide: GuideRow[] = [
  {
    id: "sample-4",
    number: "04",
    name: "City Desk",
    blocks: [
      { id: "news", title: "Evening Edition", startLabel: "7:00", offsetMinutes: 0, minutes: 60, poster: "/posters/guide-news.jpg", blurb: "The day's headlines, read straight through." },
      { id: "weather", title: "Night Weather", startLabel: "8:00", offsetMinutes: 60, minutes: 30, poster: "/posters/guide-coast.jpg", blurb: "Coastal forecast from dusk to midnight." },
    ],
  },
  {
    id: "sample-12",
    number: "12",
    name: "Open Air",
    blocks: [
      { id: "coast", title: "Blue Hour Coast", startLabel: "7:00", offsetMinutes: 0, minutes: 90, poster: "/posters/guide-coast.jpg", blurb: "A slow look along the rocks and the lighthouse." },
    ],
  },
  {
    id: "sample-18",
    number: "18",
    name: "Stage",
    blocks: [
      { id: "stage", title: "Empty House", startLabel: "7:00", offsetMinutes: 0, minutes: 45, poster: "/posters/guide-stage.jpg", blurb: "One spotlight, then the room goes quiet." },
      { id: "harbor-night", title: "Harbor Light", startLabel: "7:45", offsetMinutes: 45, minutes: 75, poster: "/posters/wide-harbor.jpg", blurb: "Night boats and the lamps along the pier." },
    ],
  },
];
