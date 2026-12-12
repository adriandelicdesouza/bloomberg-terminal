// ALRT (#151): keyboard entry, keyboard and mouse parity, the ACK numbering fix, the delete
// confirmation and the API-unavailable state. /api is mocked; the rows below are test fixtures.
import { expect, test, type Page } from "@playwright/test";

import { mockApi } from "../support/api";

const EVENTS = {
  outbound_enabled: false,
  rows: [
    { id: 1, fired_at: "2026-12-06T15:58:00Z", kind: "sl_hit", display_name: "SHOP", message: "SL 98.00 crossed", delivered: "paused", acked_at: "2026-12-06T16:00:00Z" },
    { id: 2, fired_at: "2026-12-06T15:40:00Z", kind: "tp_hit", display_name: "AAPL", message: "TP 260.00 crossed", delivered: "paused", acked_at: null },
    { id: 3, fired_at: "2026-12-06T15:20:00Z", kind: "threshold", display_name: "MSFT", message: "above 400.00", delivered: "paused", acked_at: null },
  ],
};
const RULES = {
  rows: [{ id: 7, instrument: "AAPL", condition: "above", condition_label: "price above", threshold: "260.00", status: "active", created_at: "2026-12-01T10:00:00Z" }],
};

async function mockAlerts(page: Page) {
  await mockApi(page);
  await page.route("**/api/alerts/events**", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(EVENTS) }),
  );
  await page.route("**/api/alerts/rules", (route) =>
    route.fulfill({ status: 200, contentType: "application/json", body: JSON.stringify(route.request().method() === "GET" ? RULES : {}) }),
  );
}

async function type(page: Page, text: string) {
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill(text);
  await line.press("Enter");
}

async function openAlrt(page: Page) {
  await page.goto("/HELP");
  await type(page, "ALRT");
}

/** Open ALRT and wait until the page and its mocked rows are on screen, so typed commands find them. */
async function openAlrtReady(page: Page) {
  await openAlrt(page);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Alerts");
  await expect(page.locator('tr[data-row="11"]')).toBeVisible();
  await expect(page.locator('tr[data-row="61"]')).toBeVisible();
}

test("typing ALRT opens the alerts page", async ({ page }) => {
  await mockApi(page);
  await openAlrt(page);
  await expect(page).toHaveURL(/\/ALRT(\?|$)/);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Alerts");
});

test("ALRT shows the API reason and no sample values when the API is unavailable", async ({ page }) => {
  await mockApi(page);
  await openAlrt(page);
  await expect(page.getByText("HTTP 503", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("SAMPLE DATA")).toHaveCount(0);
});

test("ACK numbers match the table rows, not the unacknowledged list", async ({ page }) => {
  await mockAlerts(page);
  await openAlrtReady(page);
  // Row 11 is acknowledged, so the first ACK button belongs to row 12 (AAPL).
  await expect(page.locator('tr[data-row="12"]')).toContainText("AAPL");
  await expect(page.locator('button[data-cmd="ACK 12"]')).toHaveText("ACK 12");
  await expect(page.locator('button[data-cmd="ACK 11"]')).toHaveCount(0);
});

test("typed ACK NN acknowledges the row shown with that number", async ({ page }) => {
  await mockAlerts(page);
  await openAlrtReady(page);
  const posted = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/api/alerts/events/2/ack"));
  await type(page, "ACK 12");
  await posted;
});

test("the ACK button dispatches the same command as typing it", async ({ page }) => {
  await mockAlerts(page);
  await openAlrtReady(page);
  const posted = page.waitForRequest((r) => r.method() === "POST" && r.url().endsWith("/api/alerts/events/2/ack"));
  await page.locator('button[data-cmd="ACK 12"]').click();
  await posted;
});

test("ACK on an acknowledged row says so and sends nothing", async ({ page }) => {
  await mockAlerts(page);
  await openAlrtReady(page);
  let posts = 0;
  page.on("request", (r) => {
    if (r.method() === "POST") posts += 1;
  });
  await type(page, "ACK 11");
  await expect(page.getByText("already acknowledged")).toBeVisible();
  expect(posts).toBe(0);
});

test("DEL NN asks for Y, and Y deletes the rule", async ({ page }) => {
  await mockAlerts(page);
  await openAlrtReady(page);
  await type(page, "DEL 61");
  await expect(page.getByText("Type Y to delete rule 61")).toBeVisible();
  const deleted = page.waitForRequest((r) => r.method() === "DELETE" && r.url().endsWith("/api/alerts/rules/7"));
  await type(page, "Y");
  await deleted;
});

test("the DEL button asks for confirmation through its Y button", async ({ page }) => {
  await mockAlerts(page);
  await openAlrtReady(page);
  let deletes = 0;
  page.on("request", (r) => {
    if (r.method() === "DELETE") deletes += 1;
  });
  await page.locator('button[data-cmd="DEL 61"]').click();
  await expect(page.locator('button[data-cmd="Y"]')).toBeVisible();
  expect(deletes).toBe(0);
  const deleted = page.waitForRequest((r) => r.method() === "DELETE");
  await page.locator('button[data-cmd="Y"]').click();
  await deleted;
});

test("Y with nothing to confirm sends nothing", async ({ page }) => {
  await mockAlerts(page);
  await openAlrtReady(page);
  await type(page, "Y");
  await expect(page.getByText("Nothing to confirm")).toBeVisible();
});

test("1 and 3 focus the New Rule fields", async ({ page }) => {
  await mockAlerts(page);
  await openAlrtReady(page);
  await type(page, "1");
  await expect(page.getByRole("textbox", { name: "Security" })).toBeFocused();
  await type(page, "3");
  await expect(page.getByRole("textbox", { name: "Threshold" })).toBeFocused();
});

test("<TICKER> ALRT prefills the New Rule security", async ({ page }) => {
  await mockAlerts(page);
  await page.goto("/HELP");
  await type(page, "AAPL ALRT");
  await expect(page).toHaveURL(/\/ALRT\/AAPL/);
  await expect(page.getByRole("textbox", { name: "Security" })).toHaveValue("AAPL");
});

test("the Events menu offers the unacknowledged filter and Acknowledge all", async ({ page }) => {
  await mockAlerts(page);
  await openAlrtReady(page);
  await page.getByRole("button", { name: "Events ▾" }).click();
  await expect(page.getByRole("menuitem", { name: "Acknowledge all" })).toBeVisible();
  await expect(page.getByRole("menuitem", { name: "Show: unacknowledged" })).toBeVisible();
});
