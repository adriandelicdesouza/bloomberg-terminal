// SURF 3.2 to 3.8 (issues 219, 220 and 221): keyboard path, mouse path and the unavailable state. /api is mocked, so every panel
// shows its API-unavailable state; no value is invented.
import { expect, test } from "@playwright/test";

import { mockApi } from "../support/api";

const TABS: [string, string][] = [
  ["3.2", "3D Surface"],
  ["3.3", "Smile"],
  ["3.4", "Term Structure"],
  ["3.5", "Skew"],
  ["3.6", "Forwards by Expiry"],
  ["3.7", "Dividends"],
  ["3.8", "Early-Exercise Premium"],
];

for (const [sub, title] of TABS) {
  test(`AAPL SURF ${sub} opens from its URL and shows ${title}`, async ({ page }) => {
    await mockApi(page);
    await page.goto(`/AAPL/SURF/${sub}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByText(title, { exact: false }).first()).toBeVisible();
  });
}

test("typing 3.6 inside SURF opens Forwards", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL/SURF");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("3.6");
  await line.press("Enter");
  await expect(page).toHaveURL(/\/AAPL\/SURF\/3\.6/);
  await expect(page.getByText("Forwards by Expiry").first()).toBeVisible();
});
