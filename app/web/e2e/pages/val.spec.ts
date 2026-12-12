// VAL (issue #123): a bare ticker opens VAL, an unknown ticker says so, and an ambiguous
// ticker lists its choices. /api/instruments/resolve is mocked per test.
import { expect, test, type Page } from "@playwright/test";

import { mockApi } from "../support/api";

const resolveWith = (page: Page, matches: object[]) =>
  page.route("**/api/instruments/resolve**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify({ status: "ok", matches }) }),
  );

async function typeOnHelp(page: Page, text: string) {
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill(text);
  await line.press("Enter");
}

test("a bare ticker opens VAL", async ({ page }) => {
  await mockApi(page);
  await resolveWith(page, [{ id: 1, ticker: "AAPL", exchange: "US", name: "Apple Inc." }]);
  await typeOnHelp(page, "AAPL");
  await expect(page).toHaveURL(/\/AAPL(\/VAL)?$/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Valuation");
});

test("an unknown ticker shows No security found", async ({ page }) => {
  await mockApi(page);
  await resolveWith(page, []);
  await typeOnHelp(page, "NOPE");
  await expect(page.getByText("No security found for NOPE").first()).toBeVisible();
});

test("an ambiguous ticker lists its choices", async ({ page }) => {
  await mockApi(page);
  await resolveWith(page, [
    { id: 1, ticker: "ACME", exchange: "NYSE", name: "Acme Corp" },
    { id: 2, ticker: "ACME", exchange: "TSX", name: "Acme Holdings" },
  ]);
  await typeOnHelp(page, "ACME");
  await expect(page.getByText("matches several securities: ACME NYSE, ACME TSX", { exact: false }).first()).toBeVisible();
});
