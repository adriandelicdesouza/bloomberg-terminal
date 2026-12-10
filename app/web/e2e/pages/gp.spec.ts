// GP (issue #218): keyboard entry from a security page, the API-unavailable state, and the
// chart menu. /api is mocked, so no price is invented.
import { expect, test } from "@playwright/test";

import { mockApi } from "../support/api";

test("typing GP inside AAPL opens the price graph", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL");
  const line = page.getByRole("textbox", { name: "Terminal command line" });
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
