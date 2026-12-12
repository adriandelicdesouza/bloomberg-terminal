// RATES (issue for RATES): keyboard entry, and the API-unavailable state with no sample values.
// /api is mocked, so no value is invented.
import { expect, test } from "@playwright/test";

import { mockApi } from "../support/api";

test("typing RATES opens the page", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("RATES");
  await line.press("Enter");
  await expect(page).toHaveURL(/RATES(\?|$)/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Rates and Curves");
});

test("RATES shows the HTTP reason and no sample values when the API is unavailable", async ({ page }) => {
  await mockApi(page);
  await page.goto("/RATES");
  await expect(page.getByText("HTTP 503", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("SAMPLE DATA")).toHaveCount(0);
});
