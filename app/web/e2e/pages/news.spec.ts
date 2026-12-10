// NEWS (#151): keyboard entry, the API-unavailable state, and the empty-query message.
// /api is mocked; no headline is invented.
import { expect, test, type Page } from "@playwright/test";

import { mockApi } from "../support/api";

async function openNews(page: Page, text: string) {
  await page.goto("/HELP");
  const line = page.getByRole("textbox", { name: "Terminal command line" });
  await line.fill(text);
  await line.press("Enter");
}

test("typing NEWS opens the news page", async ({ page }) => {
  await mockApi(page);
  await openNews(page, "NEWS");
  await expect(page).toHaveURL(/\/NEWS(\?|$)/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("News");
});

test("NEWS shows the API reason and no sample values when the API is unavailable", async ({ page }) => {
  await mockApi(page);
  await openNews(page, "NEWS");
  await expect(page.getByText("HTTP 503", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("SAMPLE DATA")).toHaveCount(0);
});

test("a query with no headlines says so", async ({ page }) => {
  await mockApi(page);
  await page.route("**/api/news**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ status: "ok", rows: [], sources_status: {}, as_of: null }),
    }),
  );
  await openNews(page, "NEWS zzz-none");
  await expect(page.getByText('No headlines for "zzz-none"')).toBeVisible();
});

test("a failed feed shows its own banner", async ({ page }) => {
  await mockApi(page);
  await page.route("**/api/news**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        status: "ok",
        rows: [],
        sources_status: { GDELT: { ok: false, reason: "HTTP 429" }, RSS: { ok: true, reason: null } },
        as_of: null,
      }),
    }),
  );
  await openNews(page, "NEWS");
  await expect(page.getByText("GDELT unavailable: HTTP 429")).toBeVisible();
});
