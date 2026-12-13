import { expect, test } from "@playwright/test";

import { LIVE_GLOBAL, mockApi } from "./support/api";

test.describe("typing a code opens its page", () => {
  for (const entry of LIVE_GLOBAL) {
    test(`${entry.code} + Enter`, async ({ page }) => {
      await mockApi(page);
      await page.goto("/HELP");
      const line = page.getByRole("combobox", { name: "Terminal command line" });
      await line.fill(entry.code);
      await line.press("Enter");
      await expect(page).toHaveURL(new RegExp(`/${entry.code}(\\?|$)`));
      await expect(page.getByRole("heading", { level: 1 })).toHaveText(entry.title);
    });
  }
});

test("a row number with no numbered rows on screen does not navigate", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("3");
  await line.press("Enter");
  await expect(page).toHaveURL(/\/HELP$/);
});
