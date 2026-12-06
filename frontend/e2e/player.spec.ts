// The player's progress saving, with saves held back on purpose so their
// timing is the same on every run (see CLAUDE.md, "Player"):
//  - never two saves at once; while one is on its way, newer positions wait
//    in one slot per video and only the newest is sent;
//  - a save that finishes after you switched videos still goes to the old
//    video and doesn't move the new one;
//  - switching Direct -> HLS continues from where you were, even while the
//    save of that spot hasn't come back yet;
//  - closing the tab still saves where you were (keepalive save).

import { expect, test } from "@playwright/test";
import {
  API,
  currentTime,
  FRONTEND,
  holdSaves,
  pause,
  play,
  playFromMovies,
  resetProgress,
  savedProgress,
  seekTo,
  videos,
  waitFor,
  type MediaItem,
} from "./helpers";

let alpha: MediaItem;
let beta: MediaItem;

test.beforeEach(async ({ page }) => {
  ({ "Alpha Test": alpha, "Beta Test": beta } = await videos(page.request));
  await resetProgress(page.request, alpha.id);
  await resetProgress(page.request, beta.id);
});

test("sends one save at a time, then only the newest waiting position", async ({ page }) => {
  const saves = await holdSaves(page);
  await page.goto("/");
  await playFromMovies(page, "Alpha Test");
  const video = page.getByTestId("player");
  await play(video);

  // Playing saves at once (then every 10 s). Keep that first save on its way.
  await waitFor("the first save", async () => (saves.sent.length === 1 ? true : undefined));

  // Two more positions while it's on its way: both must wait, and the second
  // replaces the first in the waiting slot.
  await seekTo(video, 20);
  await pause(video);
  await seekTo(video, 30);
  await play(video);
  await pause(video);
  await page.waitForTimeout(500); // room for a wrong second request to show up
  expect(saves.sent).toHaveLength(1);

  // The first save comes back: now (and only now) the newest waiting one goes.
  await saves.releaseOne();
  await waitFor("the waiting save", async () => (saves.sent.length === 2 ? true : undefined));
  const [first, second] = saves.sent;
  expect(second.id).toBe(alpha.id);
  expect(second.body.position_seconds).toBeGreaterThanOrEqual(30);
  expect(second.body.position_seconds).toBeLessThan(31);
  expect(second.body.save_seq).toBeGreaterThan(first.body.save_seq);
  expect(second.body.session_number).toBe(first.body.session_number);
  expect(saves.maxInFlight()).toBe(1);

  await saves.releaseAll();
  await expect.poll(async () => (await savedProgress(page.request, alpha.id)).position_seconds).toBeGreaterThanOrEqual(30);
  expect(saves.sent).toHaveLength(2); // the 20 s position was never sent
});

test("a late save for the previous video stays with that video", async ({ page }) => {
  // Beta was stopped at 40 s earlier (a save without numbers, like curl).
  const earlier = await page.request.put(`${API}/api/progress/${beta.id}`, {
    data: { position_seconds: 40, duration_seconds: beta.duration_seconds },
    headers: { Origin: FRONTEND },
  });
  expect(earlier.ok()).toBe(true);

  const saves = await holdSaves(page);
  await page.goto("/");
  await playFromMovies(page, "Alpha Test");
  const alphaVideo = page.getByTestId("player");
  await play(alphaVideo);
  await waitFor("the first save", async () => (saves.sent.length === 1 ? true : undefined));
  await seekTo(alphaVideo, 25);
  await pause(alphaVideo);

  // Switch to Beta while Alpha's saves are still waiting, and hold Beta's file
  // back too, so Alpha's saves come back before Beta knows where to resume.
  let betaFileAsked!: () => void;
  const betaAsked = new Promise<void>((resolve) => (betaFileAsked = resolve));
  let letBetaLoad!: () => void;
  const betaMayLoad = new Promise<void>((resolve) => (letBetaLoad = resolve));
  await page.route(`${API}/api/stream/${beta.id}/direct`, async (route) => {
    betaFileAsked();
    await betaMayLoad;
    await route.continue();
  });
  await playFromMovies(page, "Beta Test");
  await betaAsked;

  // Now Alpha's saves finish, late (while Beta is the selected video).
  const alphaAt25Answered = page.waitForResponse(
    (r) => r.url().endsWith(`/api/progress/${alpha.id}`) && r.request().postDataJSON()?.position_seconds >= 25,
  );
  await saves.releaseAll();
  await alphaAt25Answered;
  expect((await savedProgress(page.request, alpha.id)).position_seconds).toBeGreaterThanOrEqual(25);

  // Beta loads and must resume at its own 40 s, not at Alpha's 25 s.
  letBetaLoad();
  const betaVideo = page.getByTestId("player");
  await expect.poll(() => currentTime(betaVideo)).toBeGreaterThanOrEqual(39.5);

  // Every save sent while Alpha played was for Alpha, and Beta's place is untouched.
  expect(saves.sent.filter((s) => s.body.position_seconds < 39).every((s) => s.id === alpha.id)).toBe(true);
  expect((await savedProgress(page.request, beta.id)).position_seconds).toBeGreaterThanOrEqual(39.5);
});

test("switching Direct to HLS continues from the same spot before the save returns", async ({ page }) => {
  await page.goto("/");
  await playFromMovies(page, "Alpha Test");
  const video = page.getByTestId("player");
  await play(video);
  await seekTo(video, 30);
  await pause(video);
  await expect.poll(async () => (await savedProgress(page.request, alpha.id)).position_seconds).toBeGreaterThanOrEqual(30);

  // Go on to 45 s, then switch while that save is held back: the converted
  // copy must start at 45 s, not at the 30 s the server last confirmed.
  const saves = await holdSaves(page);
  await seekTo(video, 45);
  await page.getByText("HLS (converted)", { exact: true }).click();
  await expect(page.getByRole("radio", { name: "HLS (converted)" })).toBeChecked();
  // hls.js feeds the video through a MediaSource ("blob:" address), not the file.
  await expect.poll(() => page.getByTestId("player").evaluate((v: HTMLVideoElement) => v.src), { timeout: 30_000 }).toMatch(/^blob:/);
  await expect.poll(() => currentTime(page.getByTestId("player")), { timeout: 30_000 }).toBeGreaterThanOrEqual(44.5);
  expect(await currentTime(page.getByTestId("player"))).toBeLessThan(47);
  await saves.releaseAll();
});

test("closing the tab saves where you were", async ({ page, context }) => {
  await page.goto("/");
  await playFromMovies(page, "Alpha Test");
  const video = page.getByTestId("player");
  // Paused at 33 s, no normal save happens any more (they need playback or
  // a pause), so the only save that can record 33 s is the tab-closing one.
  const firstSave = page.waitForResponse((r) => r.request().method() === "PUT" && r.url().includes("/api/progress/"));
  await play(video);
  await firstSave;
  await pause(video);
  await seekTo(video, 33);

  const checker = await context.newPage(); // keeps the sign-in after the tab closes
  await page.close();
  await expect.poll(async () => (await savedProgress(checker.request, alpha.id)).position_seconds).toBeGreaterThanOrEqual(33);
});
