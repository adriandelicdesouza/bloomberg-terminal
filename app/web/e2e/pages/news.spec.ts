// NEWS (#151): keyboard entry, keyboard and mouse parity, links, the 11-93 cap, and the
// API-unavailable and empty states. /api is mocked; the headlines below are test fixtures.
import { expect, test, type Page } from "@playwright/test";

import { mockApi } from "../support/api";

const headline = (i: number) => ({
  published_at: "2026-12-06T20:40:00Z",
  title: `Fixture headline ${i}`,
  link: `https://example.test/article-${i}`,
  source_name: "Fixture Wire",
  feed: i % 2 === 0 ? "GDELT" : "Yahoo RSS",
  tickers: ["AAPL", "MSFT"],
});

async function mockNews(page: Page, count: number) {
  await mockApi(page);
  await page.route("**/api/news**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        rows: Array.from({ length: count }, (_, i) => headline(i)),
        sources_status: {},
        as_of: "2026-12-06T20:40:00Z",
      }),
    }),
  );
}

async function type(page: Page, text: string) {
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill(text);
  await line.press("Enter");
}

async function openNews(page: Page, text: string) {
  await page.goto("/HELP");
  await type(page, text);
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

test("headlines are numbered from 11 and capped at row 93", async ({ page }) => {
  await mockNews(page, 120);
  await openNews(page, "NEWS");
  await expect(page.locator('tr[data-row="11"]')).toBeVisible();
  await expect(page.locator('tr[data-row="93"]')).toBeVisible();
  await expect(page.locator('tr[data-row="94"]')).toHaveCount(0);
});

test("each headline opens its article in a new tab with safe rel", async ({ page }) => {
  await mockNews(page, 2);
  await openNews(page, "NEWS");
  const link = page.getByRole("link", { name: "Fixture headline 0" });
  await expect(link).toHaveAttribute("href", "https://example.test/article-0");
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(link).toHaveAttribute("rel", "noopener noreferrer");
  await expect(page.locator('td[title="Fixture headline 0"]')).toBeVisible();
});

test("typing a row number opens that article in a new tab", async ({ page }) => {
  await mockNews(page, 2);
  await openNews(page, "NEWS");
  await page.context().route("https://example.test/**", (r) => r.fulfill({ status: 200, contentType: "text/html", body: "<p>article</p>" }));
  await expect(page.locator('tr[data-row="11"]')).toBeVisible();
  const popup = page.waitForEvent("popup");
  await type(page, "11");
  expect((await popup).url()).toBe("https://example.test/article-0");
});

test("S cycles the source filter and refetches", async ({ page }) => {
  await mockNews(page, 1);
  await openNews(page, "NEWS");
  await expect(page.locator('tr[data-row="11"]')).toBeVisible();
  const filtered = page.waitForRequest((r) => r.url().includes("source=gdelt"));
  await type(page, "S");
  await filtered;
});

test("a ticker in the Tickers column dispatches that ticker", async ({ page }) => {
  await mockNews(page, 1);
  await openNews(page, "NEWS");
  await expect(page.locator('button[data-cmd="AAPL"]')).toBeVisible();
  const lookup = page.waitForRequest((r) => r.url().includes("/api/instruments/resolve?q=AAPL"));
  await page.locator('button[data-cmd="AAPL"]').click();
  await lookup;
});

