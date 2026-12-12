import { expect, test } from "@playwright/test";

import { mockApi } from "./support/api";

test("Esc on an empty line at the first history entry says so", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.focus();
  await line.press("Escape");
  await expect(page.getByText("Nothing to go back to")).toBeVisible();
  await expect(page).toHaveURL(/\/HELP$/);
});

test("Esc clears a non-empty line without navigating", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill("PORT");
  // Typing opens the autocomplete dropdown; the first Esc only dismisses it.
  await expect(line).toHaveAttribute("aria-expanded", "true");
  await line.press("Escape");
  await expect(line).toHaveAttribute("aria-expanded", "false");
  await expect(line).toHaveValue("PORT");
  // The second Esc clears the non-empty line.
  await line.press("Escape");
  await expect(line).toHaveValue("");
  await expect(page).toHaveURL(/\/HELP$/);
});
