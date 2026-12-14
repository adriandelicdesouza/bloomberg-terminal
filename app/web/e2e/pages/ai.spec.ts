// AI Drafts (#156): keyboard and mouse paths, states, and a 1440x900 snapshot. /api is mocked; the rows
// below are test fixtures, not real drafts.
import { expect, test, type Page } from "@playwright/test";

import { mockApi } from "../support/api";

const ROWS = [
  { id: 42, created_at: "2026-12-06T07:01:00+00:00", kind: "order_level_change", subject: "MSFT", status: "draft", post_check: "ok", model: "claude-haiku-5-5" },
  { id: 41, created_at: "2026-12-05T21:30:00+00:00", kind: "narrative", subject: "AAPL", status: "draft", post_check: "unmatched figures", model: "claude-haiku-5-5" },
];
const DETAIL: Record<number, unknown> = {
  42: { id: 42, kind: "order_level_change", subject: "MSFT", diff: [{ field: "SL", current: "400.00", proposed: "410.00" }], rationale: "raise stop", tool_refs: [], post_check: "ok", unmatched: [], model: "claude-haiku-5-5", created_at: "2026-12-06T07:01:00+00:00", status: "draft" },
  41: { id: 41, kind: "narrative", subject: "AAPL", body: "Margin is 31.7% now", tool_refs: [], post_check: "unmatched figures", unmatched: ["31.7%"], model: "claude-haiku-5-5", created_at: "2026-12-05T21:30:00+00:00", status: "draft" },
};

const json = (body: unknown, status = 200) => ({ status, contentType: "application/json", body: JSON.stringify(body) });

async function mockAi(page: Page, opts: { rows?: unknown[]; runner?: boolean } = {}) {
  await mockApi(page);
  const posts: string[] = [];
  await page.route("**/api/ai/drafts**", (route) => {
    const req = route.request();
    const path = new URL(req.url()).pathname;
    if (req.method() === "POST") {
      posts.push(path);
      return route.fulfill(json(path.endsWith("/approve") ? { applied_rows: [{ table: "pf.orders", id: 1 }] } : { status: "ok", draft_status: "rejected" }));
    }
    const m = /\/api\/ai\/drafts\/(\d+)$/.exec(path);
    if (m) return route.fulfill(json(DETAIL[Number(m[1])]));
    return route.fulfill(json({ rows: opts.rows ?? ROWS, runner_enabled: opts.runner ?? false }));
  });
  return posts;
}

async function type(page: Page, text: string) {
  const line = page.getByRole("combobox", { name: "Terminal command line" });
  await line.fill(text);
  await line.press("Enter");
}

async function openAi(page: Page) {
  await page.goto("/HELP");
  await type(page, "AI");
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("AI Drafts");
  await expect(page.locator('tr[data-row="11"]')).toBeVisible();
}

test("typing AI opens the page with its subtitle and the runner banner", async ({ page }) => {
  await mockAi(page);
  await openAi(page);
  await expect(page.getByText("DRAFTS ONLY · NOTHING CHANGES WITHOUT YOUR APPROVAL · RUNNER OFF")).toBeVisible();
  await expect(page.getByText("AI runner disabled (AI_RUNNER_ENABLED=0)")).toBeVisible();
});

test("keyboard: 11 opens a row, A then Y approves once", async ({ page }) => {
  const posts = await mockAi(page);
  await openAi(page);
  await type(page, "11");
  await expect(page.getByText("Draft 42 · order levels")).toBeVisible();
  await expect(page.getByText("410.00")).toBeVisible();
  await type(page, "A");
  await expect(page.getByText("Confirm approve?")).toBeVisible();
  expect(posts).toHaveLength(0);
  await type(page, "Y");
  await expect(page.getByText("Draft 42 approved")).toBeVisible();
  expect(posts).toEqual(["/api/ai/drafts/42/approve"]);
});

test("keyboard: N opens the next draft, R then Y rejects", async ({ page }) => {
  const posts = await mockAi(page);
  await openAi(page);
  await type(page, "11");
  await type(page, "N");
  await expect(page.getByText("Draft 41 · narrative")).toBeVisible();
  await type(page, "R");
  await type(page, "Y");
  await expect(page.getByText("Draft 41 rejected")).toBeVisible();
  expect(posts).toEqual(["/api/ai/drafts/41/reject"]);
});

test("mouse: click a row, then approve and confirm with buttons", async ({ page }) => {
  const posts = await mockAi(page);
  await openAi(page);
  await page.getByRole("button", { name: "12/06 07:01" }).click();
  await page.getByRole("button", { name: "A approve" }).first().click();
  await page.getByRole("button", { name: "Y", exact: true }).click();
  await expect(page.getByText("Draft 42 approved")).toBeVisible();
  expect(posts).toEqual(["/api/ai/drafts/42/approve"]);
});

test("a narrative is labelled Draft and its unmatched figure is marked", async ({ page }) => {
  await mockAi(page);
  await openAi(page);
  await type(page, "12");
  await expect(page.getByRole("note")).toHaveText("Draft");
  await expect(page.locator('u[title="No matching tool result"]')).toHaveText("31.7%");
});

test("empty list says No drafts (runner disabled)", async ({ page }) => {
  await mockAi(page, { rows: [] });
  await page.goto("/HELP");
  await type(page, "AI");
  await expect(page.getByText("No drafts (runner disabled)")).toBeVisible();
});

test("API unavailable shows the reason and no sample values", async ({ page }) => {
  await mockApi(page);
  await page.goto("/AI");
  await expect(page.getByText("HTTP 503", { exact: false }).first()).toBeVisible();
  await expect(page.getByText("SAMPLE DATA")).toHaveCount(0);
});

test.describe("visual snapshot", () => {
  test.skip(!process.env.CI, "baselines are generated in the CI container only");
  test("AI at 1440x900", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await mockAi(page);
    // The status bar shows the wall clock; freeze it so the baseline is stable.
    await page.clock.setFixedTime(new Date("2026-12-14T15:00:00-05:00"));
    await page.goto("/AI");
    await expect(page.locator('tr[data-row="11"]')).toBeVisible();
    // The trading-session strip shows live session state; mask it.
    await expect(page).toHaveScreenshot("AI.png", {
      fullPage: true,
      mask: [page.getByLabel("Trading sessions")],
    });
  });
});
