import { expect, test } from "@playwright/test";

import { mockApi } from "./support/api";

test("Esc on an empty line at the first history entry says so", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("textbox", { name: "Terminal command line" });
  await line.focus();
  await line.press("Escape");
  await expect(page.getByText("Nothing to go back to")).toBeVisible();
  await expect(page).toHaveURL(/\/HELP$/);
});

test("Esc clears a non-empty line without navigating", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("textbox", { name: "Terminal command line" });
  await line.fill("PORT");
  await line.press("Escape");
  await expect(line).toHaveValue("");
  await expect(page).toHaveURL(/\/HELP$/);
});
