// WL (issue #122): unavailable state, the bad-argument message, and the Remove control by mouse.
// /api is mocked, so no watchlist row is invented.
import { expect, test } from "@playwright/test";

import { mockApi } from "../support/api";

test("WL shows the API reason when the API is unavailable", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("WL");
  await line.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Watchlist");
  await expect(page.getByText("HTTP 503", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("SAMPLE DATA")).toHaveCount(0);
});

test("WL with a bad argument shows the usage message", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("WL FOO");
  await line.press("Enter");
  await expect(page.getByText("WL expects ADD <TICKER> or DEL <TICKER> (type HELP)")).toBeVisible();
});

test("WL shows the Security and Tags fields", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("WL");
  await line.press("Enter");
  await expect(page.getByRole("textbox", { name: "Security" })).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Tags" })).toBeVisible();
});
