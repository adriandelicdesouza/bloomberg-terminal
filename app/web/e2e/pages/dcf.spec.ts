// DCF security code (FQ9(c), issue #227): keyboard path, mouse path and the API-unavailable state. /api is mocked with 503,
// so the form shows the API reason and no result; no value is invented.
import { expect, test } from "@playwright/test";

import { mockApi } from "../support/api";

test("typing DCF inside a security opens the what-if page", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("DCF");
  await line.press("Enter");
  await expect(page).toHaveURL(/\/AAPL\/DCF/);
  await expect(page.getByText("DCF What-if · engine inputs").first()).toBeVisible();
});

test("the DCF page shows the API reason and no result when the calculator is unavailable", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL/DCF");
  await expect(page.getByText("DCF What-if · engine inputs").first()).toBeVisible();
  await expect(page.getByText("Run the what-if to see a result").first()).toBeVisible();
  await expect(page.getByText(/HTTP 503|API mocked/).first()).toBeVisible();
});

test("the VAL what-if link opens DCF by mouse", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL/VAL");
  await page.getByRole("button", { name: /Fair Value .* menu/ }).click();
  await page.getByText("What-if (DCF)", { exact: true }).first().click();
  await expect(page).toHaveURL(/\/AAPL\/DCF/);
  await expect(page.getByText("DCF What-if · engine inputs").first()).toBeVisible();
});

// Split layout and the editing experience, with the calculator mocked. Baseline 1920x1080 (no horizontal scroll).
const DEFAULTS = {
  status: "ok",
  value: {
    inputs: [
      { key: "wacc", label: "WACC", value: "0.085", unit: "pct" },
      { key: "g", label: "Terminal growth", value: "0.025", unit: "pct" },
    ],
    paths: {},
    as_of: "2026-12-10",
  },
  source: "API calculator",
  as_of: "2026-12-10",
};

async function mockCalculator(page: import("@playwright/test").Page, fairValue: string) {
  await page.route("**/api/**", (route) => {
    const url = route.request().url();
    const json = (body: unknown) => route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(body) });
    if (url.includes("/api/instruments/resolve")) {
      return json({ status: "ok", matches: [{ id: 42, ticker: "AAPL", exchange: null, name: "Apple Inc.", kind: "equity", currency: "USD" }] });
    }
    if (url.includes("/whatif/defaults")) return json(DEFAULTS);
    if (url.includes("/whatif")) {
      return json({ wacc: { status: "ok", value: "8.5", source: "t", as_of: "x" }, fair_value: { status: "ok", value: fairValue, source: "t", as_of: "x" }, enterprise_value: { status: "ok", value: "100", source: "t", as_of: "x" }, rows: [], as_of: "2026-12-10T00:00:00" });
    }
    return route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify({ status: "unavailable", reason: "e2e: not mocked", value: null }) });
  });
}

test("the DCF page puts inputs and results side by side with no horizontal scroll", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await mockCalculator(page, "240.65");
  await page.goto("/AAPL/DCF");
  const inputs = page.getByTestId("dcf-inputs-pane");
  const results = page.getByTestId("dcf-results-pane");
  await expect(results.getByText("Fair value / share")).toBeVisible();
  const a = await inputs.boundingBox();
  const b = await results.boundingBox();
  expect(a && b && a.x + a.width <= b.x + 1).toBe(true);
  const overflow = await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth);
  expect(overflow).toBeLessThanOrEqual(0);
});

test("editing an input updates the grid, and undo and redo move through the edits", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await mockCalculator(page, "240.65");
  await page.goto("/AAPL/DCF");
  const wacc = page.getByRole("textbox", { name: "WACC" });
  await expect(wacc).toHaveValue("0.085");
  await wacc.fill("0.09");
  await expect(wacc).toHaveValue("0.09");
  await page.getByRole("button", { name: "Undo" }).click();
  await expect(wacc).toHaveValue("0.085");
  await page.getByRole("button", { name: "Redo" }).click();
  await expect(wacc).toHaveValue("0.09");
});

test("Escape restores the value a field had when it was focused, and reset returns to filed", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await mockCalculator(page, "240.65");
  await page.goto("/AAPL/DCF");
  const g = page.getByRole("textbox", { name: "Terminal growth" });
  await g.click();
  await g.fill("0.03");
  await g.press("Escape");
  await expect(g).toHaveValue("0.025");
  await g.fill("0.03");
  await page.getByRole("button", { name: "Reset" }).nth(1).click();
  await expect(g).toHaveValue("0.025");
});

test("Run what-if shows the calculator's fair value in the results pane", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await mockCalculator(page, "312.10");
  await page.goto("/AAPL/DCF");
  await page.getByRole("button", { name: "Run what-if" }).click();
  await expect(page.getByTestId("dcf-results-pane").getByText("312.10")).toBeVisible();
});

test("the belief band says when no stored run exists, and sensitivity explains itself before a run", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await mockCalculator(page, "240.65");
  await page.goto("/AAPL/DCF");
  await expect(page.getByText("Belief band unavailable")).toBeVisible();
  await expect(page.getByRole("button", { name: "Run sensitivity" })).toBeVisible();
});

test("Run sensitivity values each input down and up and draws a bar per input", async ({ page }) => {
  await page.setViewportSize({ width: 1920, height: 1080 });
  await mockCalculator(page, "240.65");
  await page.goto("/AAPL/DCF");
  await page.getByRole("button", { name: "Run sensitivity" }).click();
  await expect(page.getByTestId("tornado-wacc")).toBeVisible();
  await expect(page.getByTestId("tornado-g")).toBeVisible();
});
