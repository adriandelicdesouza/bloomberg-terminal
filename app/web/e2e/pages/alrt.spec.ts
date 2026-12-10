// ALRT (#151): keyboard entry and the API-unavailable state. /api is mocked; no event is invented.
import { expect, test, type Page } from "@playwright/test";

import { mockApi } from "../support/api";

async function openAlrt(page: Page) {
  await page.goto("/HELP");
  const line = page.getByRole("textbox", { name: "Terminal command line" });
  await line.fill("ALRT");
  await line.press("Enter");
}

test("typing ALRT opens the alerts page", async ({ page }) => {
  await mockApi(page);
  await openAlrt(page);
  await expect(page).toHaveURL(/\/ALRT(\?|$)/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Alerts");
});

test("ALRT shows the API reason and no sample values when the API is unavailable", async ({ page }) => {
  await mockApi(page);
  await openAlrt(page);
  await expect(page.getByText("HTTP 503", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("SAMPLE DATA")).toHaveCount(0);
});
