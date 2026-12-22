// RBAL static render: the panel shows the read-only notice, the proposal, the holdout and the cost note.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { fmtDecimal, money, pct, RebalancePanel, summarise, type RebalanceResponse } from "./PortRebalance";

const proposal = {
  status: "improved",
  sharpe: "0.8123",
  current_sharpe: "0.7001",
  sharpe_change: "0.1122",
  turnover_one_way: "0.1000",
  notes: [],
  changes: [
    { name: "A", current: "0.6000", proposed: "0.5000", delta: "-0.1000", current_usd: "60000.00", proposed_usd: "50000.00", delta_usd: "-10000.00", reportable: true },
    { name: "CASH", current: "0.0000", proposed: "0.2000", delta: "0.2000", current_usd: "0.00", proposed_usd: "20000.00", delta_usd: "20000.00", reportable: true },
  ],
};

const ok: RebalanceResponse = {
  status: "ok",
  as_of: "2026-12-18",
  rf_annual: "0.0300",
  rf_source: "stored UST 10y",
  input_hash: "abcdef0123456789",
  capped: { ...proposal, current_sharpe: "0.3285", sharpe: "0.7582" },
  full_rebuild: { ...proposal, status: "improved", turnover_one_way: "0.5000" },
  cost_note: { fx_fee_rate: "0.0200", fx_fee_total: "200.00", commission_total: null, trades: 1, note: "" },
  holdout: { status: "pass", days: 126, proposed_sharpe: "1.2", current_sharpe: "0.9", equal_weight_sharpe: "0.8", margin: "0.1000" },
  excluded: { BBB: "100 trading days, needs 378" },
};

describe("RBAL panel", () => {
  it("shows the read-only notice, the proposal and the holdout result", () => {
    const html = renderToStaticMarkup(<RebalancePanel state={{ kind: "default" }} data={ok} />);
    expect(html).toContain("Nothing is booked");
    expect(html).toContain("PASSED</strong> over 126 days");
    expect(html).toContain("Sharpe ratio 0.70 now, 0.81 proposed");
    expect(html).toContain("Full rebuild");
  });

  it("keeps the commission as not set rather than zero", () => {
    const html = renderToStaticMarkup(<RebalancePanel state={{ kind: "default" }} data={ok} />);
    expect(html).toContain("Commission: not set");
    expect(html).toContain("A note only. It does not change the suggestion.");
  });

  it("shows excluded names with their reason", () => {
    const html = renderToStaticMarkup(<RebalancePanel state={{ kind: "default" }} data={ok} />);
    expect(html).toContain("Left out (not enough price history): BBB");
  });

  it("shows unavailable with the API reason", () => {
    const html = renderToStaticMarkup(
      <RebalancePanel state={{ kind: "default" }} data={{ status: "unavailable", reason: "prices older than 3 trading days: A" }} />,
    );
    expect(html).toContain("prices older than 3 trading days: A");
  });

  it("formats fractions as percentages by moving the decimal point only", () => {
    expect(pct("0.1000")).toBe("10.00%");
    expect(pct("-0.0250")).toBe("-2.50%");
    expect(pct("1")).toBe("100.00%");
    expect(pct("0")).toBe("0.00%");
    expect(pct("0.04990000")).toBe("4.99%");
  });

  it("never shows negative zero", () => {
    expect(pct("-0.0000")).toBe("0.00%");
    expect(pct("-0.00001")).toBe("0.00%");
  });

  it("formats money with separators and two decimals", () => {
    expect(money("17189.72")).toBe("$17,189.72");
    expect(money("-1471.37")).toBe("-$1,471.37");
  });

  it("formats Sharpe values to two places from the stored string", () => {
    expect(fmtDecimal("0.3285519789059619378701187742", 0, 2)).toBe("0.32");
    expect(fmtDecimal("0.758", 0, 2)).toBe("0.75");
  });

  it("summarises the proposal in plain English with the holdout verdict", () => {
    const text = summarise(ok);
    expect(text).toContain("Estimated Sharpe (shrunk return estimates, ex-ante) goes from 0.32 to 0.75");
    expect(text).toContain("beat both benchmarks");
    const failed = summarise({ ...ok, holdout: { status: "fail", days: 126, proposed_sharpe: "1.2", current_sharpe: "0.9", equal_weight_sharpe: "0.8", margin: "0.1000" } });
    expect(failed).toContain("FAILED");
    expect(failed).toContain("Do not act on this suggestion.");
  });

  it("lists only changed rows, sorted buys first, with dollar amounts", () => {
    const html = renderToStaticMarkup(<RebalancePanel state={{ kind: "default" }} data={ok} />);
    expect(html).toContain("$");
    expect(html).not.toContain("-0.00%");
    expect(html).toContain("keep as cash");
  });
});

describe("RBAL visuals", () => {
  it("draws the weight chart and the out-of-sample chart", () => {
    const html = renderToStaticMarkup(<RebalancePanel state={{ kind: "default" }} data={ok} />);
    expect(html).toContain('aria-label="Current and proposed weight by holding"');
    expect(html).toContain('aria-label="Out-of-sample Sharpe ratios"');
    expect(html).toContain("Pass line");
    expect(html).toContain("Sharpe ratio proposed");
  });

  it("omits the out-of-sample chart when the test could not run", () => {
    const html = renderToStaticMarkup(
      <RebalancePanel state={{ kind: "default" }} data={{ ...ok, holdout: { status: "unavailable", days: 10, proposed_sharpe: null, current_sharpe: null, equal_weight_sharpe: null, margin: "0.1000" } }} />,
    );
    expect(html).not.toContain('aria-label="Out-of-sample Sharpe ratios"');
  });
});

describe("RBAL charts from the API", () => {
  const chart = {
    assets: [
      { name: "A", ret: "0.10", vol: "0.20", current: "0.60", proposed: "0.50", rebuild: "0.40" },
      { name: "B", ret: "0.05", vol: "0.10", current: "0.40", proposed: "0.30", rebuild: "0.40" },
    ],
    portfolios: [
      { label: "Now", ret: "0.08", vol: "0.15", sharpe: "0.33" },
      { label: "Within limits", ret: "0.09", vol: "0.14", sharpe: "0.76" },
      { label: "Full rebuild", ret: "0.10", vol: "0.13", sharpe: "0.90" },
      { label: "Equal weight", ret: "0.07", vol: "0.12", sharpe: "0.50" },
    ],
    cash: { now: "0.00", proposed: "0.20", rebuild: "0.00" },
    path: [
      { step: "0", sharpe: "0.33", turnover: "0" },
      { step: "25", sharpe: "0.50", turnover: "0.10" },
      { step: "50", sharpe: "0.70", turnover: "0.20" },
      { step: "75", sharpe: "0.85", turnover: "0.30" },
      { step: "100", sharpe: "0.90", turnover: "0.40" },
    ],
  };

  it("draws the allocation, risk and return, and path charts", () => {
    const html = renderToStaticMarkup(<RebalancePanel state={{ kind: "default" }} data={{ ...ok, chart }} />);
    expect(html).toContain('aria-label="Allocation now and proposed"');
    expect(html).toContain('aria-label="Risk and return"');
    expect(html).toContain('aria-label="Sharpe ratio and turnover along the path to a full rebuild"');
    expect(html).toContain("Full rebuild 0.90");
  });

  it("does not draw the chart section when the API sends no chart block", () => {
    const html = renderToStaticMarkup(<RebalancePanel state={{ kind: "default" }} data={ok} />);
    expect(html).not.toContain('aria-label="Risk and return"');
  });
});
