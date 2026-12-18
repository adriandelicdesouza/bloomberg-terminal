// RBAL static render: the panel shows the read-only notice, the proposal, the holdout and the cost note.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { RebalancePanel, pct, type RebalanceResponse } from "./PortRebalance";

const proposal = {
  status: "improved",
  sharpe: "0.8123",
  current_sharpe: "0.7001",
  sharpe_change: "0.1122",
  turnover_one_way: "0.1000",
  notes: [],
  changes: [
    { name: "A", current: "0.6000", proposed: "0.5000", delta: "-0.1000", reportable: true },
    { name: "CASH", current: "0.0000", proposed: "0.2000", delta: "0.2000", reportable: true },
  ],
};

const ok: RebalanceResponse = {
  status: "ok",
  as_of: "2026-12-18",
  rf_annual: "0.0300",
  rf_source: "stored UST 10y",
  input_hash: "abcdef0123456789",
  capped: proposal,
  full_rebuild: { ...proposal, status: "improved", turnover_one_way: "0.5000" },
  cost_note: { fx_fee_rate: "0.0200", fx_fee_total: "200.00", commission_total: null, trades: 1, note: "" },
  holdout: { status: "pass", days: 126, proposed_sharpe: "1.2", current_sharpe: "0.9", equal_weight_sharpe: "0.8", margin: "0.1000" },
  excluded: { BBB: "100 trading days, needs 378" },
};

describe("RBAL panel", () => {
  it("shows the read-only notice, the proposal and the holdout result", () => {
    const html = renderToStaticMarkup(<RebalancePanel state={{ kind: "default" }} data={ok} />);
    expect(html).toContain("Nothing is booked");
    expect(html).toContain("PASS over 126 days");
    expect(html).toContain("0.7001 to 0.8123");
    expect(html).toContain("Full rebuild");
  });

  it("keeps the commission as not set rather than zero", () => {
    const html = renderToStaticMarkup(<RebalancePanel state={{ kind: "default" }} data={ok} />);
    expect(html).toContain("Commission: not set");
    expect(html).toContain("(note only, not in the ranking)");
  });

  it("shows excluded names with their reason", () => {
    const html = renderToStaticMarkup(<RebalancePanel state={{ kind: "default" }} data={ok} />);
    expect(html).toContain("BBB (100 trading days, needs 378)");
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
    expect(pct("1")).toBe("1.00%");
    expect(pct("0")).toBe("0.00%");
  });
});
