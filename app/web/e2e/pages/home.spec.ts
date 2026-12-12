// HOME (build 1): the command opens the modular home, and each module shows its own state. /api is mocked, so no data is invented.
import { expect, test } from "@playwright/test";

import { mockApi } from "../support/api";

test("typing HOME opens the home page with its modules", async ({ page }) => {
  await mockApi(page);
  await page.goto("/");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("HOME");
  await line.press("Enter");
  await expect(page).toHaveURL(/\/HOME/);
  for (const title of ["Portfolio", "Watchlist", "Market movers", "News", "Alerts", "Jobs"]) {
    await expect(page.getByRole("heading", { name: title }).first()).toBeVisible();
  }
});
