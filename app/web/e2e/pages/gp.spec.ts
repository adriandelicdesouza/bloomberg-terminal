// GP (issue #218): keyboard entry from a security page, the API-unavailable state, and the
// chart menu. /api is mocked, so no price is invented.
import { expect, test } from "@playwright/test";

import { mockApi } from "../support/api";

test("typing GP inside AAPL opens the price graph", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("GP");
  await line.press("Enter");
  await expect(page).toHaveURL(/\/AAPL\/GP/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Price Graph");
});

test("AAPL GP shows the HTTP reason and no sample values when the API is unavailable", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL/GP");
  await expect(page.getByText("HTTP 503", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("SAMPLE DATA")).toHaveCount(0);
});

// #437: the price graph draws as soon as the page opens, with no keypress in the command line.
test("AAPL GP draws the price graph on open, without typing", async ({ page }) => {
  await page.setViewportSize({ width: 1440, height: 900 });
  const bars = Array.from({ length: 60 }, (_, i) => {
    const d = new Date(Date.UTC(2026, 0, 1 + i));
    const c = (100 + i * 0.5).toFixed(2);
    return [d.toISOString().slice(0, 10), c, c, c, c, "1000"];
  });
  await page.route("**/api/**", (route) => {
    const url = route.request().url();
    if (url.includes("/api/instruments/resolve")) {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: "ok", matches: [{ id: 42, ticker: "AAPL", exchange: null, name: "Apple Inc.", kind: "equity", currency: "USD" }] }) });
    }
    if (url.includes("/prices")) {
      return route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: "ok", value: { bars, source: "test", adjusted: true, as_of: "2026-12-11" }, source: "test", as_of: "2026-12-11" }) });
    }
    return route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ status: "unavailable", reason: "e2e: not mocked", value: null }) });
  });
  // Opened the way a user opens it: from the security page, through the command line, with no
  // further input after Enter (the report says the graph only appeared after a keypress).
  await page.goto("/AAPL");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("GP");
  await line.press("Enter");
  await expect(page).toHaveURL(/\/AAPL\/GP/);
  // The chart is a canvas (or svg) inside the candle panel; it must have a real size on its own.
  const chart = page.getByRole("img", { name: "Price candles" }).first();
  await expect(chart).toBeVisible();
  await expect
    .poll(async () => (await chart.locator("canvas, svg").first().boundingBox())?.width ?? 0)
    .toBeGreaterThan(200);
});
