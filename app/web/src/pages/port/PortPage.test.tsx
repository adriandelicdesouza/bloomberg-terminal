// Static render of PORT tab 1 and tabs 2-4 for each state. Values come from SAMPLE DATA fixtures.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ok, SAMPLE, stale, unavailable, warming } from "../../fixtures/sample";
import { HoldingsPanel, AllocationPanel, WarningsPanel, type HoldingsResponse, type Holding, type WarningsResponse, type AllocationResponse } from "./PortViews";
import { ChecksPanel, HistoryPanel, StatsPanel } from "./PortExtras";
import type { ChecksResponse, HistoryResponse, StatsResponse } from "../../api/schema.gen";
import { failureState, queryState } from "../shared/data";
import { ApiError } from "../../api/client";

const holding = (over: Partial<Holding> = {}): Holding => ({
  id: "1",
  display_name: "Apple Inc",
  instrument_id: "i1",
  asset_class: "EQUITY",
  coverage: "EQUITY",
  subgroup: "Technology",
  qty: "120",
  currency: "USD",
  last: ok("231.40"),
  mv_usd: ok("27768"),
  day_pnl_pct: ok("0.8"),
  total_pnl_pct: ok("18.2"),
  fv_gap_pct: ok("-4.0"),
  tp: ok("260"),
  sl: ok("205"),
  near_sl: false,
  link: "AAPL VAL",
  ...over,
});

const holdings: HoldingsResponse = {
  rows: [holding(), holding({ id: "2", display_name: "Shop", last: unavailable("no mark"), mv_usd: unavailable("no price"), tp: null, sl: null, link: "SHOP CN VAL" })],
  totals: { mv_usd: ok("96103"), day_pnl_usd: ok("412"), total_pnl_usd: stale("7958") },
  as_of: "2026-12-05",
};

describe("PORT Holdings", () => {
  it("renders the header only while loading", () => {
    const html = renderToStaticMarkup(<HoldingsPanel state={{ kind: "loading" }} />);
    expect(html).toContain("Holdings - Based on Ledger ▾");
    expect(html).not.toContain("<table");
  });

  it("renders unavailable with the API reason", () => {
    const html = renderToStaticMarkup(<HoldingsPanel state={{ kind: "unavailable", reason: "HTTP 503", source: "API" }} />);
    expect(html).toContain("Unavailable");
    expect(html).toContain("HTTP 503");
  });

  it("renders the error line with retry time", () => {
    const html = renderToStaticMarkup(<HoldingsPanel state={{ kind: "error", status: 503, retryInS: 60 }} />);
    expect(html).toContain("Request failed: 503. Retrying in 60s.");
  });

  it("renders rows with n/a for an unavailable price and the excluded-count footer", () => {
    const html = renderToStaticMarkup(<HoldingsPanel state={{ kind: "default" }} data={holdings} />);
    expect(html).toContain("11) ");
    expect(html).toContain("Apple Inc");
    expect(html).toContain("data-row=\"12\"");
    expect(html).toContain("+0.80%");
    expect(html).toContain("n/a");
    expect(html).toContain("Total excludes 1 holdings without a price");
    expect(html).toContain("STALE");
  });

  it("shows the empty-ledger line", () => {
    const html = renderToStaticMarkup(<HoldingsPanel state={{ kind: "default" }} data={{ ...holdings, rows: [] }} />);
    expect(html).toContain("No positions · type TRD to book a trade");
  });

  it("does not format a value that is not ok", () => {
    const html = renderToStaticMarkup(<HoldingsPanel state={{ kind: "default" }} data={{ ...holdings, rows: [holding({ last: warming() })] }} />);
    expect(html).toContain("warming up");
    expect(html).not.toContain("231.40");
  });
});

describe("PORT Allocation and Warnings", () => {
  const alloc: AllocationResponse = {
    rows: [
      { bucket: "EQUITY", current_pct: ok("58.0"), target_pct: ok("55.0"), diff_pct: ok("3.0") },
      { bucket: "ETF", current_pct: ok("18.1"), target_pct: null, diff_pct: null },
    ],
    as_of: "2026-12-05",
  };

  it("titles the allocation by the selected dimension", () => {
    expect(renderToStaticMarkup(<AllocationPanel state={{ kind: "default" }} data={alloc} by="currency" />)).toContain("Allocation by Currency (%)");
    expect(renderToStaticMarkup(<AllocationPanel state={{ kind: "default" }} data={alloc} by="class" />)).toContain("41) EQUITY");
  });

  it("drills an allocation bucket into its holdings", () => {
    const drill: AllocationResponse = {
      rows: [
        {
          bucket: "Technology",
          current_pct: ok("70.0"),
          target_pct: null,
          diff_pct: null,
          members: [
            { display_name: "AAPL", instrument_id: "i1", link: "AAPL US", mv_usd: ok("27768"), pct: ok("60.0") },
            { display_name: "MSFT", instrument_id: "i2", link: "MSFT US", mv_usd: ok("8000"), pct: ok("10.0") },
          ],
        },
        { bucket: "Energy", current_pct: ok("30.0"), target_pct: null, diff_pct: null, members: [] },
      ],
      as_of: "2026-12-05",
    };
    const html = renderToStaticMarkup(<AllocationPanel state={{ kind: "default" }} data={drill} by="subgroup" />);
    expect(html).toContain("Allocation by Subgroup (%)");
    expect(html).toContain("Holdings in");
    expect(html).toContain("AAPL");
    expect(html).toContain("MSFT");
  });

  it("shows the warnings banner while notifications are off", () => {
    const warnings: WarningsResponse = { rows: [{ id: "w", instrument_id: "i", severity: "high", message: "SHOP within 2.1% of SL", link: "SHOP CN VAL" }], notify_outbound_enabled: false };
    const html = renderToStaticMarkup(<WarningsPanel state={{ kind: "default" }} data={warnings} />);
    expect(html).toContain("51) SHOP within 2.1% of SL");
    expect(html).toContain("Notifications paused (development)");
  });
});

describe("PORT tabs 2-4 (issue 226)", () => {
  const stats: StatsResponse = { rows: [{ id: "1", display_name: "Apple Inc", weight: ok("27.1"), risk_share: ok("31.0") }], as_of: "2026-12-05" };
  const history: HistoryResponse = { rows: [{ date: "2026-12-04", nav_usd: ok("96103"), day_pnl_usd: ok("412") }], as_of: "2026-12-05" };
  const checks: ChecksResponse = { rows: [{ id: "c", check: "Ledger ties to NAV", status: "fail", message: "off by 0.01" }], as_of: "2026-12-05" };

  it("renders stats weights and risk share", () => {
    const html = renderToStaticMarkup(<StatsPanel state={{ kind: "default" }} data={stats} />);
    expect(html).toContain("Weights and Risk Share");
    expect(html).toContain("27.1%");
  });

  it("renders history rows", () => {
    expect(renderToStaticMarkup(<HistoryPanel state={{ kind: "default" }} data={history} />)).toContain("2026-12-04");
  });

  it("renders checks with the status word", () => {
    const html = renderToStaticMarkup(<ChecksPanel state={{ kind: "default" }} data={checks} />);
    expect(html).toContain("FAIL");
    expect(html).toContain("off by 0.01");
  });

  it("shows the route-not-built state for a 404", () => {
    const state = queryState({ isPending: false, isError: true, error: new ApiError(404, null, "HTTP 404"), data: undefined });
    const html = renderToStaticMarkup(<StatsPanel state={state} />);
    expect(html).toContain("API route not available yet");
  });

  it("uses the SAMPLE label on the fixtures", () => {
    expect(SAMPLE).toBe("SAMPLE DATA");
    expect(failureState(new TypeError("fetch failed"))).toEqual({ kind: "error", status: "network", retryInS: 60 });
  });
});
