// Page states (#119 and the page issues): unavailable, error, loading and empty, with the API absent.
import { expect, test } from "@playwright/test";

import { LIVE_GLOBAL, mockApi } from "./support/api";

test("with the API returning 503 a live page says unavailable and shows no sample data", async ({ page }) => {
  await mockApi(page);
  await page.goto("/PORT");
  await expect(page.getByText(/unavailable/i).first()).toBeVisible();
  await expect(page.getByText("SAMPLE DATA")).toHaveCount(0);
});

test("a network failure shows the request-failed state", async ({ page }) => {
  await page.route("**/api/**", (route) => route.abort("failed"));
  await page.goto("/PORT");
  await expect(page.getByText(/Request failed: network/).first()).toBeVisible();
});

test("a slow API shows Loading before the answer arrives", async ({ page }) => {
  await page.route("**/api/**", async (route) => {
    await new Promise((r) => setTimeout(r, 3_000));
    await route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ status: "unavailable", reason: "slow" }) });
  });
  await page.goto("/PORT");
  await expect(page.getByText("Loading…").first()).toBeVisible();
});

// HELP is built from the registry only and makes no API call, so it is not in this loop.
test.describe("every live global page shows Unavailable with the API absent", () => {
  for (const entry of LIVE_GLOBAL.filter((c) => c.code !== "HELP")) {
    test(`${entry.code}`, async ({ page }) => {
      await mockApi(page);
      await page.goto(`/${entry.code}`);
      await expect(page.getByText(/unavailable/i).first()).toBeVisible({ timeout: 10_000 });
    });
  }
});

// Empty: no live page has a fixture that returns an empty ok result yet. Left open until a page issue adds one.
test.fixme("empty state shows the empty message for an ok result with no rows", async () => {});
