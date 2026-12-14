import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { BandControls } from "./BandControls";
import { bandSummary, parseBand, type BandMeta } from "./band";
import { ContractDetailView, type ContractResponse } from "./ContractDetail";
import { chainColumns } from "./OptPage";

const meta: BandMeta = {
  band: "p90",
  k_low: "90.00",
  k_high: "110.00",
  sigma_used: "0.25",
  total_count: 40,
  filtered_count: 12,
};

describe("P90 band", () => {
  it("defaults to p90 and rejects unknown values", () => {
    expect(parseBand(null)).toBe("p90");
    expect(parseBand("bogus")).toBe("p90");
    expect(parseBand("outside_p90")).toBe("outside_p90");
    expect(parseBand("all")).toBe("all");
  });

  it("shows the three controls with p90 pressed and the band_meta summary", () => {
    const html = renderToStaticMarkup(
      <BandControls band="p90" meta={meta} onChange={vi.fn()} />,
    );
    expect(html).toContain("Query outside P90");
    expect(html).toMatch(/aria-pressed="true"[^>]*>P90</);
    expect(html).toContain("showing 12 of 40 contracts");
    expect(bandSummary(meta)).toContain("sigma 0.25");
  });

  it("adds a detail column only when a handler is given, and the button reports the contract_id", () => {
    expect(chainColumns().some((c) => c.key === "detail")).toBe(false);
    const onSelect = vi.fn();
    const col = chainColumns(() => 31, onSelect).find(
      (c) => c.key === "detail",
    );
    if (!col?.render) throw new Error("detail column missing");
    const row = { label: "100 C", contract_id: "c1" } as never;
    const el = col.render(row) as { props: { onClick: () => void } };
    el.props.onClick();
    expect(onSelect).toHaveBeenCalledWith("c1");
  });

  it("adds a trade column when onTrade is given and dispatches TRD route with suggested side", () => {
    expect(chainColumns().some((c) => c.key === "trade")).toBe(false);
    const onTrade = vi.fn();
    const col = chainColumns(() => 31, undefined, onTrade).find((c) => c.key === "trade");
    if (!col?.render) throw new Error("trade column missing");
    const row = {
      label: "100C",
      occ_symbol: "AAPL270115C00100000",
      mid: { status: "ok", value: "1.10", source: "t", as_of: "2026-12-12" },
      model: { status: "ok", value: "1.25", source: "t", as_of: "2026-12-12" },
      gap: { status: "ok", value: "-0.15", source: "t", as_of: "2026-12-12" },
    } as never;
    const el = col.render(row) as { props: { onClick: () => void } };
    el.props.onClick();
    expect(onTrade).toHaveBeenCalledWith({
      kind: "global",
      code: "TRD",
      query: "instrument=AAPL270115C00100000&side=BUY&price=1.10",
    });
  });
});

describe("ContractDetailView", () => {
  const data: ContractResponse = {
    status: "ok",
    contract: {
      contract_id: "c1",
      underlying_id: "u",
      symbol: "AAPL",
      strike: "100",
      right: "C",
      expiry: "2027-01-15",
      exercise_style: "american",
    },
    quote: {
      bid: "1.00",
      ask: "1.20",
      mid: "1.10",
      quote_status: "ok",
      as_of: "2026-12-12",
    },
    analytics: {
      iv: "0.25",
      model_price: "1.15",
      delta: "0.5",
      gamma: "0.02",
      theta: "-0.03",
      vega: "0.1",
      rho: null,
    },
    history: [{ ts: "2026-12-11", mid: "1.05", iv: "0.24" }],
    variance_curves: { vs_spot: [], vs_vol: [], vs_days: [] },
  };

  it("renders contract, greeks, n/a for missing values, TRD button, and unavailable curves", () => {
    const html = renderToStaticMarkup(<ContractDetailView data={data} onTrade={vi.fn()} />);
    expect(html).toContain("AAPL 2027-01-15 100 C");
    expect(html).toContain("Delta");
    expect(html).toContain("25.0%");
    expect(html).toContain("n/a");
    expect(html).toContain("TRD");
    expect(html).toContain("Price and delta vs spot: unavailable");
  });
});
