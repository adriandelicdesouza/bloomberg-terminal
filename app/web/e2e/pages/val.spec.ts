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

// VAL valuation page (docs/design/valuation-ux.md): the sensitivity grid, its range and the WACC panel.
const okVal = (value: unknown) => ({ status: "ok", value, source: "erp_engine", as_of: "2026-12-08" });
const cell = (v: string) => okVal(v);
const sensitivityBody = {
  wacc: ["7.50", "8.00"],
  terminal_growth: ["2.50", "3.00"],
  cells: [
    [cell("231.40"), cell("250.10")],
    [cell("205.00"), { status: "unavailable", reason: "engine refused these inputs" }],
  ],
  range_low: "205.00",
  range_high: "250.10",
  base_wacc: "8.00",
  base_terminal_growth: "3.00",
  as_of: "2026-12-08",
};

async function openValFor(page: Page, sensitivity: object) {
  await mockApi(page);
  await resolveWith(page, [{ id: 1, ticker: "AAPL", exchange: "US", name: "Apple Inc." }]);
  // Registered after mockApi, so these take precedence for their routes.
  await page.route("**/api/val/*/sensitivity**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(sensitivity) }),
  );
  await page.route("**/api/val/*/latest**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify(okVal({ rows: [], run_id: "1", prior_run_id: null, engine_version: "t", as_of: "2026-12-08" })),
    }),
  );
  await page.goto("/AAPL/VAL");
}

test("VAL shows the sensitivity grid, range and WACC panel", async ({ page }) => {
  await openValFor(page, okVal(sensitivityBody));
  await expect(page.getByRole("heading", { name: "Sensitivity · WACC x terminal growth" })).toBeVisible();
  await expect(page.getByRole("cell", { name: "231.40" })).toBeVisible();
  await expect(page.getByText("Sensitivity range 205.00 to 250.10")).toBeVisible();
  await expect(page.getByRole("heading", { name: "WACC breakdown" })).toBeVisible();
});

test("VAL shows the grid as unavailable with the API reason, not a blank panel", async ({ page }) => {
  await openValFor(page, { status: "unavailable", reason: "No valuation run for AAPL yet" });
  await expect(page.getByText("No valuation run for AAPL yet").first()).toBeVisible();
});

test("VAL shows a refused grid cell as n/a", async ({ page }) => {
  await openValFor(page, okVal(sensitivityBody));
  await expect(page.getByRole("cell", { name: "n/a" })).toBeVisible();
});

test("VAL base case and refused cell are named in text for screen readers", async ({ page }) => {
  await openValFor(page, okVal(sensitivityBody));
  // The base case (WACC 8.00, growth 3.00) is the refused cell in this fixture.
  await expect(page.getByRole("cell", { name: /n\/a.*engine refused these inputs.*\(base case\)/ })).toBeVisible();
  await expect(page.getByRole("cell", { name: "231.40" })).toBeVisible();
});

// The shell's status strip is outside VAL and is not checked here. The VAL panels must fit the phone width.
test("VAL panels fit a phone width without clipping or sideways scroll", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await openValFor(page, okVal(sensitivityBody));
  const panel = page.getByRole("region", { name: "Sensitivity · WACC x terminal growth" });
  await expect(panel).toBeVisible();
  const box = await panel.boundingBox();
  expect(box && box.x + box.width).toBeLessThanOrEqual(390);
  const clipped = await page.getByRole("table", { name: /Fair value per share/ }).evaluate((t) => t.scrollWidth > t.parentElement!.clientWidth + 1);
  expect(clipped).toBe(false);
});
