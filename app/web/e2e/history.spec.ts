import { expect, test } from "@playwright/test";

import { mockApi } from "./support/api";

test("browser back and forward move between codes", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("PORT");
  await line.press("Enter");
  await expect(page).toHaveURL(/\/PORT$/);
  await page.goBack();
  await expect(page).toHaveURL(/\/HELP$/);
  await page.goForward();
  await expect(page).toHaveURL(/\/PORT$/);
});

test("the Back button returns to the previous page", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("PORT");
  await line.press("Enter");
  await expect(page).toHaveURL(/\/PORT$/);
  await page.getByRole("button", { name: "◀ 94) Back" }).click();
  await expect(page).toHaveURL(/\/HELP$/);
});
