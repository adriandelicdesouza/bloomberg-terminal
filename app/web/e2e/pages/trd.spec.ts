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
    await route.fulfill({ status: 201, contentType: "application/json", body: JSON.stringify({ id: "T1" }) });
  });
  await openTrd(page);
  await page.getByRole("textbox", { name: "Security" }).fill("AAPL");
  await page.getByRole("textbox", { name: "Security" }).press("Tab");
  await page.getByRole("textbox", { name: "Qty" }).fill("1");
  await page.getByRole("textbox", { name: "Price" }).fill("10");
  await page.getByRole("button", { name: /Book/ }).dblclick();
  await expect(page.getByText("Trade T1 booked")).toBeVisible();
  expect(posts).toBe(1);
});
