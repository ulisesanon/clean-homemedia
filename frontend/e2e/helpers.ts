// Shared pieces for the browser tests.

import { type APIRequestContext, expect, type Locator, type Page, type Request, type Route } from "@playwright/test";

export const FRONTEND = "http://localhost:3000";
export const API = "http://localhost:8000";
export const USERNAME = "tester";
export const PIN = "2468";

export type MediaItem = { id: number; title: string; duration_seconds: number | null };
export type SavedProgress = { position_seconds: number; completed: boolean };
export type SaveBody = { position_seconds: number; duration_seconds: number | null; session_number: number; save_seq: number };

/** Ask `check` every 200 ms until it returns something (gives up after `ms`). */
export async function waitFor<T>(what: string, check: () => Promise<T | undefined>, ms = 30_000): Promise<T> {
  const deadline = Date.now() + ms;
  for (;;) {
    const value = await check();
    if (value !== undefined) return value;
    if (Date.now() > deadline) throw new Error(`timed out waiting for ${what}`);
    await new Promise((resolve) => setTimeout(resolve, 200));
  }
}

/** The test videos, by title ("Alpha Test", "Beta Test"). */
export async function videos(api: APIRequestContext): Promise<Record<string, MediaItem>> {
  const response = await api.get(`${API}/api/media?version=2`);
  expect(response.ok()).toBe(true);
  const list = (await response.json()) as MediaItem[];
  return Object.fromEntries(list.map((item) => [item.title, item]));
}

/** What the server has saved for a video (as the signed-in test account). */
export async function savedProgress(api: APIRequestContext, id: number): Promise<SavedProgress> {
  const response = await api.get(`${API}/api/progress/${id}`);
  expect(response.ok()).toBe(true);
  return (await response.json()) as SavedProgress;
}

/** Forget a video's progress and history ("Mark unwatched"), so each test starts fresh. */
export async function resetProgress(api: APIRequestContext, id: number) {
  const response = await api.put(`${API}/api/media/${id}/watched`, {
    data: { watched: false },
    headers: { Origin: FRONTEND },
  });
  expect(response.ok()).toBe(true);
}

/** True for the player's progress saves (PUT /api/progress/<id>). */
export const saveId = (request: Request) => Number(/\/api\/progress\/(\d+)$/.exec(request.url())?.[1]);

/**
 * Holds every progress save back until the test lets it go, and records the
 * order they were sent in. `inFlight` counts saves the page is waiting on, so
 * a test can check that the player never sends two at once.
 */
export async function holdSaves(page: Page) {
  const held: { route: Route; request: Request; body: SaveBody }[] = [];
  const sent: { id: number; body: SaveBody }[] = [];
  let inFlight = 0;
  let maxInFlight = 0;
  let passThrough = false;
  await page.route(/\/api\/progress\/\d+$/, async (route, request) => {
    if (request.method() !== "PUT") return route.fallback();
    const body = request.postDataJSON() as SaveBody;
    sent.push({ id: saveId(request), body });
    if (passThrough) return route.continue();
    inFlight += 1;
    maxInFlight = Math.max(maxInFlight, inFlight);
    held.push({ route, request, body });
  });
  return {
    sent,
    held,
    maxInFlight: () => maxInFlight,
    /** Let the oldest held save through to the real backend. */
    async releaseOne() {
      const next = held.shift();
      if (!next) throw new Error("no held save to release");
      await next.route.continue();
      inFlight -= 1;
    },
    /** Let every save through from now on. */
    async releaseAll() {
      passThrough = true;
      while (held.length) {
        await held.shift()!.route.continue();
        inFlight -= 1;
      }
    },
  };
}

/** Open a video's details from the Movies tab and press Play. */
export async function playFromMovies(page: Page, title: string) {
  await page.getByRole("tab", { name: "Movies" }).click();
  await page.getByRole("tabpanel").getByRole("button", { name: title, exact: false }).first().click();
  await page.getByTestId("detail-panel").getByTestId("play-button").click();
}

/** Jump the video to `seconds` and wait until the jump has finished. */
export const seekTo = (video: Locator, seconds: number) =>
  video.evaluate(
    (v: HTMLVideoElement, to) =>
      new Promise<void>((resolve) => {
        v.addEventListener("seeked", () => resolve(), { once: true });
        v.currentTime = to;
      }),
    seconds,
  );

/** Start playing and wait until it really plays. The player starts a video
 * by itself once it's loaded, so it may already be playing. */
export const play = (video: Locator) =>
  video.evaluate(async (v: HTMLVideoElement) => {
    if (!v.paused && v.readyState > 2) return;
    const playing = new Promise((resolve) => v.addEventListener("playing", resolve, { once: true }));
    await v.play();
    await playing;
  });

/** Pause and wait for the "pause" event (it fires later, and the player saves on it). */
export const pause = (video: Locator) =>
  video.evaluate(
    (v: HTMLVideoElement) =>
      new Promise<void>((resolve) => {
        if (v.paused) return resolve();
        v.addEventListener("pause", () => resolve(), { once: true });
        v.pause();
      }),
  );
export const currentTime = (video: Locator) => video.evaluate((v: HTMLVideoElement) => v.currentTime);
export const isPaused = (video: Locator) => video.evaluate((v: HTMLVideoElement) => v.paused);
