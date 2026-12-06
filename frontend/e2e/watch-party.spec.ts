// Watch Party in two real browser windows: play, pause and jumps by one
// viewer are followed by the other, and the follower never sends them back
// (the echo guard in WatchPartyView.tsx). A bounced change would show up as
// an extra message from the follower and an extra state_version on the server.

import { type Page, type WebSocket, expect, test } from "@playwright/test";
import { API, currentTime, isPaused, pause, play, seekTo } from "./helpers";

type Sent = { type: string; position_seconds?: number };

/** Everything this page sends to the party, except heartbeats. */
function recordPartyMessages(page: Page): Sent[] {
  const sent: Sent[] = [];
  page.on("websocket", (ws: WebSocket) => {
    if (!ws.url().includes("/api/watchparty/ws/")) return;
    ws.on("framesent", ({ payload }) => {
      const message = JSON.parse(String(payload)) as Sent;
      if (message.type !== "heartbeat") sent.push(message);
    });
  });
  return sent;
}

const types = (sent: Sent[]) => sent.map((m) => m.type);

test("one viewer's play, jump and pause are followed, never echoed", async ({ page: host, browser }) => {
  const hostSent = recordPartyMessages(host);
  await host.goto("/");
  await host.getByRole("tab", { name: "Movies" }).click();
  await host.getByRole("tabpanel").getByRole("button", { name: "Alpha Test" }).first().click();
  await host.getByTestId("detail-panel").getByRole("button", { name: "Watch Party" }).click();
  const code = (await host.getByTestId("party-room-code").innerText()).trim();
  expect(code).toMatch(/^[A-Z0-9]{6}$/);

  // A second window (same account; each connection is its own member) joins.
  const guestContext = await browser.newContext({ storageState: "e2e/.run/signed-in.json" });
  const guest = await guestContext.newPage();
  const guestSent = recordPartyMessages(guest);
  await guest.goto("/");
  await guest.getByRole("tab", { name: "Party" }).click();
  await guest.getByTestId("party-code").fill(code);
  await guest.getByRole("button", { name: "Join" }).click();

  const hostVideo = host.getByTestId("party-player");
  const guestVideo = guest.getByTestId("party-player");
  for (const page of [host, guest]) {
    await expect(page.getByTestId("party-room")).toContainText("connected");
    // Both viewers are listed. In development mode React connects twice, and
    // the old connection's clean-up used to delete the host's member row.
    await expect(page.getByTestId("party-members").locator("li")).toHaveCount(2);
  }
  // Both videos are ready (the room's first state is applied once they can play).
  for (const video of [hostVideo, guestVideo]) {
    await expect.poll(() => video.evaluate((v: HTMLVideoElement) => v.readyState)).toBeGreaterThanOrEqual(3);
  }
  const roomVersion = async () => {
    const response = await host.request.get(`${API}/api/watchparty/rooms/${code}`);
    return ((await response.json()) as { state_version: number }).state_version;
  };
  const startVersion = await roomVersion();

  // 1. The host presses play: the guest plays too, and sends nothing.
  await play(hostVideo);
  await expect.poll(() => isPaused(guestVideo)).toBe(false);

  // 2. The host jumps to 30 s: the guest follows, and sends nothing.
  //    Listen for the guest's "seeked" first, so the check below runs only
  //    after the page has handled (and swallowed) it.
  await guestVideo.evaluate((v: HTMLVideoElement) => {
    (v as HTMLVideoElement & { seekedDone?: Promise<void> }).seekedDone = new Promise((resolve) =>
      v.addEventListener("seeked", () => setTimeout(resolve, 0), { once: true }),
    );
  });
  await seekTo(hostVideo, 30);
  await expect.poll(() => currentTime(guestVideo)).toBeGreaterThanOrEqual(29);
  await guestVideo.evaluate(
    (v: HTMLVideoElement) =>
      Promise.race([
        (v as HTMLVideoElement & { seekedDone?: Promise<void> }).seekedDone,
        new Promise((_, reject) => setTimeout(() => reject(new Error("guest never finished seeking")), 10_000)),
      ]),
  );

  // 3. The guest pauses (their own action, so it is sent): the host pauses,
  //    and the host sends nothing back.
  await pause(guestVideo);
  await expect.poll(() => isPaused(hostVideo)).toBe(true);
  await host.waitForTimeout(1_000); // room for a wrong echo to show up

  expect(types(hostSent)).toEqual(["play", "seek"]);
  expect(types(guestSent)).toEqual(["pause"]);
  // Exactly three changes reached the server: nothing bounced.
  expect(await roomVersion()).toBe(startVersion + 3);
  // And they ended up in the same place.
  expect(Math.abs((await currentTime(hostVideo)) - (await currentTime(guestVideo)))).toBeLessThan(1.5);

  await guestContext.close();
});
