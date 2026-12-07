// Search opens from the task bar as a panel over the page. Its results must
// be on top of the posters, and "Request title" must be clickable there (the
// task bar once sat under the page, so the posters covered the results).
// TMDB and Radarr/Sonarr aren't reachable in the tests, so the search and
// request answers are made up here with page.route.

import { expect, type Page, test } from "@playwright/test";

const online = Array.from({ length: 6 }, (_, i) => ({
  tmdb_id: 100 + i,
  media_type: "movie",
  title: `Online ${i}`,
  year: 2020,
  overview: null,
  poster_path: null,
  in_library: false,
  request: null,
}));

async function fakeSearch(page: Page) {
  await page.route(/\/api\/search\?/, (route) =>
    route.fulfill({
      json: {
        library: [],
        online,
        online_error: null,
        can_request: true,
        tmdb: true,
        radarr: true,
        sonarr: true,
      },
    }),
  );
}

/** Each "Request title" button that something else covers (empty = all clickable). */
function coveredButtons(page: Page) {
  return page.evaluate(() =>
    Array.from(document.querySelectorAll('[data-testid="request-button"]'))
      .filter((button) => {
        const box = button.getBoundingClientRect();
        const top = document.elementFromPoint(
          box.x + box.width / 2,
          box.y + box.height / 2,
        );
        return !(top && button.contains(top));
      })
      .map(
        (button) =>
          button.closest('[data-testid="online-result"]')?.textContent ?? "?",
      ),
  );
}

async function openSearch(page: Page) {
  await page.getByRole("button", { name: "Search", exact: true }).click();
  await page.getByTestId("search-input").fill("Online");
  await expect(page.getByTestId("online-result")).toHaveCount(online.length);
}

for (const tab of ["Library", "Movies"]) {
  test(`search results sit above the posters (${tab})`, async ({ page }) => {
    await page.setViewportSize({ width: 1280, height: 900 });
    await fakeSearch(page);
    await page.goto("/");
    await page.getByRole("tab", { name: tab }).click();
    await expect(
      page.getByRole("button", { name: "Alpha Test" }).first(),
    ).toBeVisible();
    await openSearch(page);
    expect(await coveredButtons(page)).toEqual([]);
  });
}

test("Request title sends the request, and a failed one offers Try again", async ({
  page,
}) => {
  await fakeSearch(page);
  const sent: number[] = [];
  await page.route(/\/api\/requests$/, (route, request) => {
    if (request.method() !== "POST") return route.fallback();
    const { tmdb_id } = request.postDataJSON() as { tmdb_id: number };
    sent.push(tmdb_id);
    // The first try fails (Radarr down), the second goes through.
    const status = sent.length === 1 ? "failed" : "sent";
    return route.fulfill({
      json: {
        id: 1,
        tmdb_id,
        media_type: "movie",
        title: "Online 0",
        year: 2020,
        poster_path: null,
        status,
        detail: status === "failed" ? "Radarr is down" : null,
      },
    });
  });
  await page.goto("/");
  await openSearch(page);
  const first = page.getByTestId("online-result").first();
  await first.getByTestId("request-button").click();
  await expect(first.getByTestId("request-button")).toHaveText(/Try again/);
  await first.getByTestId("request-button").click();
  await expect(first.getByTestId("requested-button")).toBeVisible();
  expect(sent).toEqual([100, 100]);
});

test("on a short screen the last result can still be scrolled into view", async ({
  page,
}) => {
  // A phone turned sideways: the panel stays under the fixed task bar, so the
  // list itself must fit in the space left below the search box.
  await page.setViewportSize({ width: 568, height: 320 });
  await fakeSearch(page);
  await page.goto("/");
  await openSearch(page);
  const list = page.getByTestId("search-results");
  await list.evaluate((element) => element.scrollTo(0, element.scrollHeight));
  const box = await page.getByTestId("request-button").last().boundingBox();
  expect(box).not.toBeNull();
  expect(box!.y + box!.height).toBeLessThanOrEqual(320);
});
