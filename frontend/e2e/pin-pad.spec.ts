// The PIN keypad sends a PIN only with its OK key or at the 6th digit, never
// after a pause: a pause after "1234" used to send part of "123456"
// (CodeRabbit review of PR #32).

import { expect, type Page, test } from "@playwright/test";
import { API, FRONTEND } from "./helpers";

test.use({ storageState: { cookies: [], origins: [] } }); // start signed out

async function addProfile(page: Page, name: string, pin: string) {
  const answer = await page.request.post(`${API}/api/auth/profiles`, {
    headers: { Origin: FRONTEND },
    data: { display_name: name, pin },
  });
  expect(answer.ok()).toBe(true);
}

async function press(page: Page, digits: string) {
  for (const digit of digits) await page.getByRole("button", { name: digit, exact: true }).click();
}

async function openTile(page: Page, name: string) {
  await page.goto("/");
  await page.getByTestId("profile-tile").filter({ hasText: name }).click({ timeout: 20_000 });
}

test("a pause after four digits of a six-digit PIN sends nothing", async ({ page }) => {
  await addProfile(page, "Six", "135790");
  await openTile(page, "Six");
  await press(page, "1357");
  await page.waitForTimeout(1500);
  await expect(page.getByTestId("auth-error")).toHaveCount(0);
  await expect(page.getByTestId("profile-button")).toHaveCount(0);
  await press(page, "90"); // the sixth digit sends it
  await expect(page.getByTestId("profile-button")).toContainText("Six");
});

test("a four-digit PIN is sent with OK", async ({ page }) => {
  await addProfile(page, "Four", "8642");
  await openTile(page, "Four");
  await press(page, "8642");
  await page.waitForTimeout(1500);
  await expect(page.getByTestId("profile-button")).toHaveCount(0);
  await page.getByTestId("pin-ok").click();
  await expect(page.getByTestId("profile-button")).toContainText("Four");
});
