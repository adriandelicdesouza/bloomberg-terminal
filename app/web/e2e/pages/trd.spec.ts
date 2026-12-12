// TRD (issue #121): unavailable state, server field errors, and a double-click on Book.
// /api is mocked. The instrument resolves to one match so the booking request is reachable.
import { expect, test, type Page } from "@playwright/test";

import { mockApi } from "../support/api";

const resolveOne = (page: Page) =>
  page.route("**/api/instruments/resolve**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        status: "ok",
        matches: [{ id: 1, name: "Apple Inc.", exchange: "NASDAQ", currency: "USD" }],
      }),
    }),
  );

async function openTrd(page: Page) {
  await page.goto("/HELP");
  const line = page.getByRole("textbox", { name: "Terminal command line" });
  await line.fill("TRD");
  await line.press("Enter");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Trades and Orders");
}

test("TRD shows the API reason when the API is unavailable", async ({ page }) => {
  await mockApi(page);
  await openTrd(page);
  await expect(page.getByText("HTTP 503", { exact: false }).first()).toBeVisible();
});

test("a server field error appears under its field and focus moves to it", async ({ page }) => {
  await mockApi(page);
  await resolveOne(page);
  await page.route("**/api/trades", (route) =>
    route.request().method() === "POST"
      ? route.fulfill({
          status: 422,
          contentType: "application/json",
          body: JSON.stringify({ detail: { fields: { price: "Price must be positive" } } }),
        })
      : route.fallback(),
  );
  await openTrd(page);
  await page.getByRole("textbox", { name: "Security" }).fill("AAPL");
  await page.getByRole("textbox", { name: "Security" }).press("Tab");
  await page.getByRole("textbox", { name: "Qty" }).fill("1");
  await page.getByRole("combobox", { name: /Side/ }).selectOption("BUY");
  await page.getByRole("textbox", { name: "Price" }).fill("10");
  await page.getByRole("button", { name: /Book/ }).click();
  await expect(page.getByText("Price must be positive")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Price" })).toBeFocused();
});

test("a double-click on Book sends one booking request", async ({ page }) => {
  await mockApi(page);
  await resolveOne(page);
  let posts = 0;
  await page.route("**/api/trades", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    posts += 1;
    await new Promise((r) => setTimeout(r, 800));
    await route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({ status: "ok", item: { id: "T1" } }) });
  });
  await openTrd(page);
  await page.getByRole("textbox", { name: "Security" }).fill("AAPL");
  await page.getByRole("textbox", { name: "Security" }).press("Tab");
  await page.getByRole("textbox", { name: "Qty" }).fill("1");
  await page.getByRole("combobox", { name: /Side/ }).selectOption("BUY");
  await page.getByRole("textbox", { name: "Price" }).fill("10");
  await page.getByRole("button", { name: /Book/ }).dblclick();
  await expect(page.getByText("Trade T1 booked")).toBeVisible();
  expect(posts).toBe(1);
});

test("the open form autofills FX from the stored rate with its source and date, and previews the position", async ({ page }) => {
  await mockApi(page);
  await resolveOne(page);
  await page.route("**/api/fx/rate**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({ status: "ok", value: "0.73000000", source: "FRED DEXCAUS", as_of: "2026-12-04", flags: [] }),
    }),
  );
  await page.route("**/api/trades/preview", (route) =>
    route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        status: "ok",
        account: "MAIN",
        position_before: { quantity: "0", direction: null },
        position_after: { quantity: "10", direction: "long", cost_basis_usd: "1001.00", avg_cost_usd: "100.10" },
        cash_before: {},
        cash_after: { USD: "-1001.00" },
        cash_delta: { USD: "-1001.00" },
        fx_source: "FRED DEXCAUS 2026-12-04",
      }),
    }),
  );
  await openTrd(page);
  await page.getByRole("textbox", { name: "Security" }).fill("AAPL");
  await page.getByRole("textbox", { name: "Security" }).press("Tab");
  await page.getByRole("textbox", { name: "Qty" }).fill("10");
  await page.getByRole("textbox", { name: "Price" }).fill("100");
  await expect(page.getByRole("textbox", { name: "FX to USD" })).toHaveValue("0.73000000");
  await expect(page.getByText("FRED DEXCAUS 2026-12-04")).toBeVisible();
  await expect(page.getByText("Position 0.00 → 10.00 · cost basis USD 1,001.00")).toBeVisible();
});

test("the form stays open after a booking, clears qty and price, and keeps the side", async ({ page }) => {
  await mockApi(page);
  await resolveOne(page);
  await page.route("**/api/trades", (route) =>
    route.request().method() === "POST"
      ? route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({ status: "ok", item: { id: 5 } }) })
      : route.fallback(),
  );
  await openTrd(page);
  await page.getByRole("combobox", { name: "Side" }).selectOption("SELL");
  await page.getByRole("textbox", { name: "Security" }).fill("AAPL");
  await page.getByRole("textbox", { name: "Security" }).press("Tab");
  await page.getByRole("textbox", { name: "Qty" }).fill("1");
  await page.getByRole("combobox", { name: /Side/ }).selectOption("BUY");
  await page.getByRole("textbox", { name: "Price" }).fill("10");
  await page.getByRole("button", { name: /Book/ }).click();
  await expect(page.getByText("Trade 5 booked")).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Qty" })).toHaveValue("");
  await expect(page.getByRole("textbox", { name: "Price" })).toHaveValue("");
  await expect(page.getByRole("combobox", { name: "Side" })).toHaveValue("SELL");
  await expect(page.getByRole("textbox", { name: "Security" })).toBeVisible();
});
