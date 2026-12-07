// API mock for e2e: every /api call is answered with an `unavailable` Val built from the SAMPLE DATA fixtures.
import type { Page } from "@playwright/test";

import { unavailable } from "../../src/fixtures/sample";
import { CODES } from "../../src/codes/codes";

export async function mockApi(page: Page): Promise<void> {
  await page.route("**/api/**", (route) =>
    route.fulfill({ status: 503, contentType: "application/json", body: JSON.stringify(unavailable("e2e: API mocked")) }),
  );
}

/** Live global pages with no arguments: the codes that can be opened without a ticker or a series. */
export const LIVE_GLOBAL = CODES.filter((c) => c.status === "live" && c.scope === "global" && !c.args);

/** Live security pages (opened as /<TICKER>/<CODE>); checked by axe with the sample ticker. */
export const LIVE_SECURITY = CODES.filter((c) => c.status === "live" && c.scope === "security");
export const SAMPLE_TICKER = "AAPL";
