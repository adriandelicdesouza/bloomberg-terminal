// #608: editable allocation targets, History range and activity, Stats attribution and relative metrics.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ActivityPanel, ChecksPanel, rangeStart } from "./PortExtras";
import { AttributionPanel, BenchmarkPanel, type StatisticsResponse } from "./PortStats";
import { AllocationPanel, type AllocationResponse } from "./PortViews";

const ok = (value: string) => ({ status: "ok" as const, value, source: "t", as_of: "2026-12-01" });

describe("Allocation targets", () => {
  const data: AllocationResponse = {
    rows: [
      { bucket: "EQUITY", current_pct: ok("70.0"), target_pct: ok("60.0"), diff_pct: ok("10.0"), members: [] },
      { bucket: "CASH", current_pct: ok("30.0"), target_pct: null, diff_pct: null, members: [] },
    ],
    as_of: "",
  };
  it("renders an editable Target % input per row, Cash included", () => {
    const html = renderToStaticMarkup(<AllocationPanel state={{ kind: "default" }} data={data} by="group" onSetTarget={() => {}} />);
    expect(html).toContain('aria-label="Target % for CASH"');
    expect(html).toContain('aria-label="Target % for EQUITY"');
    expect(html).toContain("Diff %");
  });
  it("is read-only text without a save handler", () => {
    const html = renderToStaticMarkup(<AllocationPanel state={{ kind: "default" }} data={data} by="group" />);
    expect(html).not.toContain("Target % for");
  });
});

describe("History", () => {
  it("maps range names to start dates", () => {
    const today = new Date("2026-12-12T00:00:00Z");
    expect(rangeStart("all", today)).toBeNull();
    expect(rangeStart("ytd", today)).toBe("2026-01-01");
    expect(rangeStart("1m", today)).toBe("2026-11-12");
  });
  it("shows trades and cash flows in one table", () => {
    const html = renderToStaticMarkup(
      <ActivityPanel
        state={{ kind: "default" }}
        data={{
          status: "ok",
          as_of: "",
          rows: [
            { id: "trade-1", date: "2026-12-01", type: "trade", kind: "buy", symbol: "AAPL", quantity: "10", price: "100", currency: "USD", amount: "1000" },
            { id: "cash-2", date: "2026-12-02", type: "cash", kind: "deposit", symbol: null, quantity: null, price: null, currency: "USD", amount: "500" },
          ],
        }}
      />,
    );
    expect(html).toContain("BUY AAPL");
    expect(html).toContain("deposit");
  });
});

describe("Checks and Stats", () => {
  it("prints n/a checks", () => {
    const html = renderToStaticMarkup(
      <ChecksPanel state={{ kind: "default" }} data={{ status: "ok", as_of: "", rows: [{ id: "drift", check: "Target allocation drift", status: "na", message: "no targets set" }] }} />,
    );
    expect(html).toContain("NA");
    expect(html).toContain("no targets set");
  });
  const stats = {
    status: "ok",
    rf_annual: "0.04",
    as_of: "2026-12-01",
    window: null,
    metrics: [],
    drawdown: null,
    correlation: null,
    benchmark: { symbol: "SPY", overlap_days: 30, correlation: ok("0.9"), beta: ok("1.1"), alpha: ok("2.0"), tracking_error: ok("3.0"), information_ratio: ok("0.5") },
    attribution: { basis: "Unrealised", by_sector: [{ name: "Tech", pnl_usd: ok("100"), share_pct: ok("100.00") }], by_security: [], skipped: ["XYZ"] },
  } as StatisticsResponse;
  it("shows alpha, tracking error and information ratio", () => {
    const html = renderToStaticMarkup(<BenchmarkPanel state={{ kind: "default" }} data={stats} />);
    expect(html).toContain("Alpha");
    expect(html).toContain("Tracking error");
    expect(html).toContain("Information ratio");
  });
  it("shows attribution and the skipped names", () => {
    const html = renderToStaticMarkup(<AttributionPanel state={{ kind: "default" }} data={stats} />);
    expect(html).toContain("Tech");
    expect(html).toContain("XYZ");
  });
});
