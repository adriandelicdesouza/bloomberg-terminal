// OPT (issue for OPT): keyboard entry, and the API-unavailable state with no sample values.
// /api is mocked, so no value is invented.
import { expect, test } from "@playwright/test";

import { mockApi } from "../support/api";

test("typing OPT opens the page", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("OPT");
  await line.press("Enter");
  await expect(page).toHaveURL(/\/AAPL\/OPT/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Options");
});

test("OPT shows the HTTP reason and no sample values when the API is unavailable", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL/OPT");
  await expect(page.getByText("HTTP 503", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("SAMPLE DATA")).toHaveCount(0);
});

// Freeze: the top of the terminal stays on screen on the options page, and the table headers stick under it.
test("the top of the terminal is frozen on the options page", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL/OPT");
  const frozen = page.getByTestId("frozen-top");
  await expect(frozen).toBeVisible();
  const position = await frozen.evaluate((el) => getComputedStyle(el).position);
  expect(position).toBe("sticky");
});
