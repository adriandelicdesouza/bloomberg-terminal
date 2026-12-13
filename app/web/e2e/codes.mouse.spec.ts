// Mouse path (#119 HELP): every clickable code link dispatches the same command string that typing it would.
import { expect, test } from "@playwright/test";

import { mockApi } from "./support/api";

// HELP code links only: the shell chrome (Back, Export, Settings) also carries data-cmd and is not a HELP link.
const LINK_SELECTOR = "table button[data-cmd]";

// Each link is visited and typed: roughly 2 navigations per command, so this needs more than the default 30 s.
test.setTimeout(240_000);

test("each HELP link dispatches the same command string as typing it", async ({ page }) => {
  await mockApi(page);
  await page.goto("/HELP");
  await expect(page.locator(LINK_SELECTOR).first()).toBeVisible();
  const commands = await page.locator(LINK_SELECTOR).evaluateAll((els) => els.map((el) => el.getAttribute("data-cmd") ?? ""));
  expect(commands.length).toBeGreaterThan(0);

  for (const cmd of commands) {
    // Clicked link.
    await page.goto("/HELP");
    await page.locator(`${LINK_SELECTOR}[data-cmd="${cmd}"]`).click();
    await page.waitForTimeout(300);
    const clicked = new URL(page.url());

    // Typed command string.
    await page.goto("/HELP");
    const line = page.getByRole("combobox", { name: "Terminal command line" });
    await line.fill(cmd);
    await line.press("Enter");
    await page.waitForTimeout(300);
    const typed = new URL(page.url());

    expect(clicked.pathname + clicked.search, `command ${cmd}`).toBe(typed.pathname + typed.search);
  }
});
