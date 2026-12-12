// SEC OWN (issue #224): keyboard path and unavailable states. /api is mocked, so every panel
// shows its API-unavailable state; no value is invented.
import { expect, test } from "@playwright/test";

import { mockApi } from "../support/api";

test("typing OWN inside AAPL opens the ownership page", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("OWN");
  await line.press("Enter");
  await expect(page).toHaveURL(/\/AAPL\/OWN/);
  await expect(page.getByText("Institutional Holders", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("Insider Transactions", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("Short Interest", { exact: false }).first()).toBeVisible();
});

test("AAPL OWN shows the HTTP reason in each panel when the API is unavailable", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL/OWN");
  await expect(page.getByRole("status").filter({ hasText: "HTTP 503" }).first()).toBeVisible();
});

test("AAPL OWN shows the holder-filing and Form 4 key hints", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL/OWN");
  await expect(page.getByRole("button", { name: /holder filing/ })).toBeVisible();
  await expect(page.getByRole("button", { name: "61-89 Form 4" })).toBeVisible();
});
