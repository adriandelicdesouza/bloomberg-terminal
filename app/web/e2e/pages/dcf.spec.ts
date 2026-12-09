// DCF security code (FQ9(c), issue #227): keyboard path, mouse path and the API-unavailable state. /api is mocked with 503,
// so the form shows the API reason and no result; no value is invented.
import { expect, test } from "@playwright/test";

import { mockApi } from "../support/api";

test("typing DCF inside a security opens the what-if page", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AAPL");
  const line = page.getByRole("textbox", { name: "Terminal command line" });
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
