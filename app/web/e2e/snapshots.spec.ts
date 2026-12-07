// Visual snapshots (#212). Baselines come from the CI container only and are not committed.
// Skipped locally on purpose: run with CI=1 inside the CI image, then `npx playwright test snapshots --update-snapshots` there to create them.
import { expect, test } from "@playwright/test";

import { mockApi } from "./support/api";

test.describe("visual snapshots", () => {
  test.skip(!process.env.CI, "baselines are generated in the CI container only");

  for (const code of ["HELP", "PORT"]) {
    test(`${code} at 1440x900`, async ({ page }) => {
      await mockApi(page);
      await page.goto(`/${code}`);
      await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
      await expect(page).toHaveScreenshot(`${code}.png`, { fullPage: true });
    });
  }
});
