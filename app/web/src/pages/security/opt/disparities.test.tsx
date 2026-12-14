import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { DisparitiesPanel, disparityColumns, type DisparityRow } from "./DisparitiesPanel";
import { suggestedSide, trdRoute } from "./tradeLink";

const okVal = (value: string) => ({ status: "ok", value, source: "test", as_of: "2026-12-14T00:00:00Z" });

const sampleRows: DisparityRow[] = [
  {
    contract_id: 101,
    symbol: "AAPL",
    occ_symbol: "AAPL270122C00250000",
    label: "250C 01/22",
    expiry: "2027-01-22",
    bid: okVal("4.10"),
    ask: okVal("4.30"),
    mid: okVal("4.20"),
    model: okVal("4.60"),
    gap: okVal("-0.40"),
    gap_pct: okVal("-8.70"),
    edge_over_spread: okVal("4.00"),
    signal: okVal("CHEAP"),
    actionable: true,
  },
  {
    contract_id: 102,
    symbol: "AAPL",
    occ_symbol: "AAPL270219P00240000",
    label: "240P 02/19",
    expiry: "2027-02-19",
    bid: okVal("3.00"),
    ask: okVal("3.60"),
    mid: okVal("3.30"),
    model: okVal("3.10"),
    gap: okVal("0.20"),
    gap_pct: okVal("6.45"),
    edge_over_spread: okVal("0.67"),
    signal: okVal("RICH"),
    actionable: false,
  },
];

describe("DisparitiesPanel", () => {
  it("renders disparity rows with signal, spread clearance, formatted numbers, DES and TRD buttons", () => {
    const html = renderToStaticMarkup(
      <DisparitiesPanel state={{ kind: "default" }} sec="AAPL" rows={sampleRows} onSelect={vi.fn()} onTrade={vi.fn()} />,
    );
    expect(html).toContain("Disparity Scanner");
    expect(html).toContain("AAPL");
    expect(html).toContain("250C 01/22");
    expect(html).toContain("CHEAP");
    expect(html).toContain("CLEAR");
    expect(html).toContain("RICH");
    expect(html).toContain("WIDE");
    expect(html).toContain("-0.40");
    expect(html).toContain("+6.45%");
    expect(html).toContain("4.00x");
    expect(html).toContain("DES");
    expect(html).toContain("TRD");
  });

  it("wires DES button to onSelect with contract_id", () => {
    const onSelect = vi.fn();
    const col = disparityColumns(onSelect).find((c) => c.key === "detail");
    if (!col?.render) throw new Error("detail column missing");
    const row = sampleRows[0];
    if (!row) throw new Error("sample row missing");
    const el = col.render(row) as { props: { onClick: () => void } };
    el.props.onClick();
    expect(onSelect).toHaveBeenCalledWith("101");
  });

  it("wires TRD button to onTrade with suggested BUY/SELL side, OCC symbol, and mid price", () => {
    const onTrade = vi.fn();
    const col = disparityColumns(undefined, onTrade).find((c) => c.key === "trade");
    if (!col?.render) throw new Error("trade column missing");
    const cheapRow = sampleRows[0];
    const richRow = sampleRows[1];
    if (!cheapRow || !richRow) throw new Error("sample rows missing");

    (col.render(cheapRow) as { props: { onClick: () => void } }).props.onClick();
    expect(onTrade).toHaveBeenNthCalledWith(1, {
      kind: "global",
      code: "TRD",
      query: "instrument=AAPL270122C00250000&side=BUY&price=4.20",
    });

    (col.render(richRow) as { props: { onClick: () => void } }).props.onClick();
    expect(onTrade).toHaveBeenNthCalledWith(2, {
      kind: "global",
      code: "TRD",
      query: "instrument=AAPL270219P00240000&side=SELL&price=3.30",
    });
  });

  it("omits side when there is no disparity", () => {
    expect(suggestedSide({ gap: "0.00", mid: "4.00", model: "4.00" })).toBeUndefined();
    expect(trdRoute({ instrument: "AAPL270122C00250000", side: undefined, price: "4.00" })).toEqual({
      kind: "global",
      code: "TRD",
      query: "instrument=AAPL270122C00250000&price=4.00",
    });
  });
});
