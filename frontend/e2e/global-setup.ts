// Runs once before the browser tests, after Playwright has started the
// backend and the page: creates the first (administrator) account with the
// setup code from the backend's log, adds a viewer profile and saves its
// sign-in cookie for every test,
// and waits until the library scan has found the two test videos.

import { readFile } from "node:fs/promises";
import path from "node:path";
import { request } from "@playwright/test";
import { API, FRONTEND, PIN, USERNAME, waitFor } from "./helpers";

const RUN_DIR = path.join(__dirname, ".run");

async function setupCode(): Promise<string> {
  return waitFor("the setup code in e2e/.run/backend.log", async () => {
    const log = await readFile(path.join(RUN_DIR, "backend.log"), "utf8").catch(() => "");
    return /setup code: ([A-Z0-9]{8})/.exec(log)?.[1];
  });
}

export default async function globalSetup() {
  // The backend refuses POSTs whose Origin isn't the page (RejectOtherWebsites).
  const api = await request.newContext({ baseURL: API, extraHTTPHeaders: { Origin: FRONTEND } });
  const setup = await api.post("/api/auth/setup", {
    data: { username: USERNAME, pin: PIN, display_name: "Tester", setup_code: await setupCode() },
  });
  if (!setup.ok()) throw new Error(`creating the test account failed: ${setup.status()} ${await setup.text()}`);

  // The administrator gets a dashboard instead of the library, so the tests
  // watch as an ordinary adult profile (open: no PIN) added by the admin.
  const viewer = await api.post("/api/users", { data: { username: "viewer", display_name: "Viewer" } });
  if (!viewer.ok()) throw new Error(`adding the viewer profile failed: ${viewer.status()} ${await viewer.text()}`);
  const signIn = await api.post("/api/auth/login", { data: { profile_id: (await viewer.json()).id } });
  if (!signIn.ok()) throw new Error(`signing in as the viewer failed: ${signIn.status()} ${await signIn.text()}`);

  await waitFor("the library scan to find both test videos", async () => {
    const media = await api.get("/api/media?version=2");
    return media.ok() && (await media.json()).length === 2 ? true : undefined;
  });

  await api.storageState({ path: path.join(RUN_DIR, "signed-in.json") });
  await api.dispose();
}
