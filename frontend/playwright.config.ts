import { defineConfig, devices } from "@playwright/test";

// Browser tests (Playwright): a real Chromium plays real videos against the
// real backend and database. Run with "npm run e2e" (see docs/checks.md).
// Playwright starts the backend (e2e/start-backend.sh) and the page (next dev)
// by itself, and stops them at the end.
//
// The tests run one at a time on purpose: they share one test account and one
// backend, and the timing tests hold requests back on purpose.
export default defineConfig({
  testDir: "e2e",
  globalSetup: "./e2e/global-setup.ts",
  fullyParallel: false,
  workers: 1,
  forbidOnly: !!process.env.CI,
  // No automatic retries: a test that only passes on a second try is a real
  // problem (timing) and should show up as a failure.
  retries: 0,
  timeout: 60_000,
  expect: { timeout: 10_000 },
  reporter: process.env.CI ? [["list"], ["html", { open: "never" }]] : "list",
  use: {
    baseURL: "http://localhost:3000",
    storageState: "e2e/.run/signed-in.json",
    trace: "retain-on-failure",
    ...devices["Desktop Chrome"],
    launchOptions: {
      // Videos may start without a click (the tests have no person to click).
      args: ["--autoplay-policy=no-user-gesture-required"],
      // Optional: a Chromium already on this computer (when Playwright's own
      // download isn't available).
      executablePath: process.env.PLAYWRIGHT_CHROMIUM_PATH || undefined,
    },
  },
  webServer: [
    {
      command: "bash e2e/start-backend.sh",
      url: "http://127.0.0.1:8000/health",
      timeout: 120_000,
      reuseExistingServer: false, // every run needs a fresh, empty database
      stdout: "ignore", // it's in e2e/.run/backend.log
    },
    {
      command: "npm run dev -- --port 3000",
      url: "http://localhost:3000",
      timeout: 120_000,
      reuseExistingServer: !process.env.CI,
      env: { NEXT_TELEMETRY_DISABLED: "1", NEXT_PUBLIC_API_URL: "auto" },
    },
  ],
});
