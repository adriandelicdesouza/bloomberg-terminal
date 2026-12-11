// Static render of PORT tab 1 and tabs 2-4 for each state. Values come from SAMPLE DATA fixtures.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ok, SAMPLE, stale, unavailable, warming } from "../../fixtures/sample";
import { HoldingsPanel, AllocationPanel, WarningsPanel, type HoldingsResponse, type Holding, type WarningsResponse, type AllocationResponse } from "./PortViews";
import { ChecksPanel, HistoryPanel } from "./PortExtras";
import { BenchmarkPanel, CorrelationPanel, StatisticsPanel, heatBackground, type StatisticsResponse } from "./PortStats";
import type { ChecksResponse, HistoryResponse } from "../../api/schema.gen";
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

  it("shows each holding inside its bucket as a stacked bar for every view", () => {
    const withHoldings: AllocationResponse = {
      rows: [
        {
          bucket: "EQUITY",
          current_pct: ok("58.0"),
          target_pct: null,
          diff_pct: null,
          members: [
            { display_name: "COST", instrument_id: "10", link: "COST", mv_usd: ok("1000.0"), pct: ok("40.0") },
            { display_name: "BBD.B", instrument_id: "3", link: "BBD.B", mv_usd: ok("500.0"), pct: ok("18.0") },
          ],
        },
      ],
      as_of: "2026-12-05",
    };
    for (const by of ["group", "coverage", "subgroup"]) {
      const html = renderToStaticMarkup(<AllocationPanel state={{ kind: "default" }} data={withHoldings} by={by} />);
      expect(html).toContain('aria-label="Holdings by bucket"');
      expect(html).toContain('aria-label="Holdings in EQUITY"');
      expect(html).toContain("COST");
    }
  });

  it("draws a pie with a legend for every allocation view and keeps the table", () => {
    for (const by of ["group", "coverage", "subgroup"]) {
      const html = renderToStaticMarkup(<AllocationPanel state={{ kind: "default" }} data={alloc} by={by} />);
      expect(html).toContain("pie chart");
      expect(html).toContain("<path");
      expect(html).toContain("value n/a");
      expect(html).toContain("<table");
    }
    const group = renderToStaticMarkup(<AllocationPanel state={{ kind: "default" }} data={alloc} by="group" />);
    expect(group).toContain("All groups");
    const sub = renderToStaticMarkup(<AllocationPanel state={{ kind: "default" }} data={alloc} by="subgroup" />);
    expect(sub).toContain("All subgroups");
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
  const stats: StatisticsResponse = {
    status: "ok",
    rf_annual: "0",
    as_of: "2026-12-09",
    window: { start: "2026-09-01", end: "2026-12-09", observations: 52 },
    metrics: [
      { key: "sharpe", label: "Sharpe ratio", unit: "x", value: ok("1.25") },
      { key: "cagr", label: "Annualised return (CAGR)", unit: "%", value: { status: "unavailable", reason: "needs at least 20 daily returns (have 5)" } },
    ],
    drawdown: { max: ok("-4.20"), peak: "2026-10-01", trough: "2026-10-15", current: ok("-1.10") },
    benchmark: { symbol: "SPY", overlap_days: 50, correlation: ok("0.82"), beta: ok("0.91") },
    correlation: {
      symbols: [{ id: "1", name: "AAPL" }, { id: "2", name: "MSFT" }],
      matrix: [[ok("1.00"), ok("0.70")], [ok("0.70"), ok("1.00")]],
      reason: null,
    },
  };
  const history: HistoryResponse = { rows: [{ date: "2026-12-04", nav_usd: ok("96103"), day_pnl_usd: ok("412") }], as_of: "2026-12-05" };
  const checks: ChecksResponse = { rows: [{ id: "c", check: "Ledger ties to NAV", status: "fail", message: "off by 0.01" }], as_of: "2026-12-05" };

  it("renders the statistics with their basis and an unavailable reason", () => {
    const html = renderToStaticMarkup(<StatisticsPanel state={{ kind: "default" }} data={stats} />);
    expect(html).toContain("Sharpe ratio");
    expect(html).toContain("1.25");
    expect(html).toContain("-4.20%");
    expect(html).toContain("2026-10-01");
    expect(html).toContain("needs at least 20 daily returns");
  });

  it("renders beta and correlation against the benchmark", () => {
    const html = renderToStaticMarkup(<BenchmarkPanel state={{ kind: "default" }} data={stats} />);
    expect(html).toContain("Against SPY");
    expect(html).toContain("0.91");
    expect(html).toContain("0.82");
  });

  it("renders the holdings correlation matrix", () => {
    const html = renderToStaticMarkup(<CorrelationPanel state={{ kind: "default" }} data={stats} />);
    expect(html).toContain("AAPL");
    expect(html).toContain("0.70");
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
    const html = renderToStaticMarkup(<StatisticsPanel state={state} />);
    expect(html).toContain("API route not available yet");
  });

  it("uses the SAMPLE label on the fixtures", () => {
    expect(SAMPLE).toBe("SAMPLE DATA");
    expect(failureState(new TypeError("fetch failed"))).toEqual({ kind: "error", status: "network", retryInS: 60 });
  });
});

describe("correlation colour", () => {
  it("tints positive values up and negative values down, strength by size", () => {
    expect(heatBackground("0.9")).toContain("var(--text-up)");
    expect(heatBackground("-0.9")).toContain("var(--text-down)");
    expect(heatBackground("0.1")).toContain("15%");
    expect(heatBackground("0")).toBeUndefined();
  });
});

