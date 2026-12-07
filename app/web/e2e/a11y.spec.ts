// axe (#213): every registered live global page, WCAG 2.1 A and AA, zero violations, plus the extra assertions.
import AxeBuilder from "@axe-core/playwright";
import { expect, test } from "@playwright/test";

import { LIVE_GLOBAL, mockApi } from "./support/api";

for (const entry of LIVE_GLOBAL) {
  test(`${entry.code} has no WCAG 2.1 A/AA violations`, async ({ page }) => {
    await mockApi(page);
    await page.goto(`/${entry.code}`);
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();

    const results = await new AxeBuilder({ page }).withTags(["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"]).analyze();
    expect(results.violations.map((v) => `${v.id}: ${v.help}`)).toEqual([]);

    await expect(page.getByRole("heading", { level: 1 })).toHaveCount(1);
    // Every table header cell in a thead carries scope="col".
    await expect(page.locator("table thead th:not([scope='col'])")).toHaveCount(0);
    await expect(page.getByRole("textbox", { name: "Terminal command line" })).toBeVisible();
  });
}
