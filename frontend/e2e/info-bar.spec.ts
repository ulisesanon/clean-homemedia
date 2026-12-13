// The TV-style info bar over the player: showing when a video opens, gone a
// few seconds after it starts playing, back on pause, gone again on play.
// It never takes clicks: the video's own controls stay usable under it.

import { expect, test } from "@playwright/test";
import { pause, play, playFromMovies, resetProgress, videos } from "./helpers";

test("shows on open and on pause, hides while playing", async ({ page }) => {
  const { "Alpha Test": alpha } = await videos(page.request);
  await resetProgress(page.request, alpha.id);
  await page.goto("/");
  await playFromMovies(page, "Alpha Test");
  const video = page.getByTestId("player");
  const bar = page.getByTestId("info-bar");

  await expect(bar).toHaveAttribute("data-visible", "true");
  await expect(bar).toContainText("Alpha Test");
  await expect(bar).toHaveCSS("pointer-events", "none");

  // Starts playing by itself; the bar fades after about five seconds.
  await expect(bar).toHaveAttribute("data-visible", "false", { timeout: 15_000 });

  await pause(video);
  await expect(bar).toHaveAttribute("data-visible", "true");
  await play(video);
  await expect(bar).toHaveAttribute("data-visible", "false");
  await pause(video);
});
