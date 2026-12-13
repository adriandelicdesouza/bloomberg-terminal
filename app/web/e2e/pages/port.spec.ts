// PORT (issue #120): API-unavailable states, and the function tabs by keyboard and by mouse.
// /api is mocked, so no value is invented; every panel shows its reason.
import { expect, test } from "@playwright/test";

import { mockApi } from "../support/api";

test("PORT shows the API reason and no sample values when the API is unavailable", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("PORT");
  await line.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Portfolio Overview");
  await expect(page.getByText("Portfolio unavailable: HTTP 503").first()).toBeVisible();
  await expect(page.getByText("SAMPLE DATA")).toHaveCount(0);
});

test("typing 2 on PORT opens the Stats tab (keyboard)", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("PORT");
  await line.press("Enter");
  await line.fill("2");
  await line.press("Enter");
  await expect(page).toHaveURL(/PORT\b.*2|PORT 2/);
});

test("clicking the Stats tab dispatches the same command as typing it (mouse)", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("PORT");
  await line.press("Enter");
  const tab = page.getByRole("navigation").getByRole("link", { name: /Stats/ }).first();
  await tab.click();
  await expect(page).toHaveURL(/PORT\b.*2|PORT 2/);
});
