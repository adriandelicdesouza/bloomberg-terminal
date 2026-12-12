// Static renders for the M3 step 2 group A gaps: HELP, PORT, TRD, WL (SET is unchanged).
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { CODES } from "../codes/codes";
import { DataTable, type Column } from "../design";
import { asVal } from "./shared/data";
import { HelpView } from "./help/HelpPage";
import { filterKind, PAGE_SIZE, TradeDetailPanel, TradesPanel, toTradeRow, type TradeRow } from "./trd/TrdPage";
import { DeleteConfirm, parseArg, WatchlistPanel } from "./wl/WlPage";
import { AllocationPanel, HoldingsPanel } from "./port/PortViews";
import type { Val } from "../api/val";

const html = (el: React.ReactElement) => renderToStaticMarkup(el);

describe("HELP: Show planned", () => {
  it("hides planned codes when the toggle is off and labels the menu item", () => {
    // AI went live in #156; a synthetic planned entry stands in for the planned state.
    const wl = CODES.find((e) => e.code === "WL");
    if (!wl) throw new Error("WL missing from the registry");
    const planned = { ...wl, code: "PLANX", help: "AI drafts", status: "planned" as const, milestone: "M6" as const };
    const entries = [...CODES, planned];
    const on = html(<HelpView entries={entries} showPlanned onTogglePlanned={() => undefined} />);
    const off = html(<HelpView entries={entries} showPlanned={false} onTogglePlanned={() => undefined} />);
    expect(on).toContain("AI drafts (planned, M6)");
    expect(off).not.toContain("AI drafts (planned, M6)");
    expect(off).toContain("Enter runs");
  });
});

const trade = (over: Partial<TradeRow> = {}): TradeRow => ({
  id: "7",
  trade_date: "2026-12-04",
  side: "BUY",
  display_name: "Instrument 3",
  instrument_id: "3",
  qty: "10",
  price: "100",
  currency: "USD",
  fx_usd: { status: "unavailable", reason: "no FX" },
  value_usd: { status: "unavailable", reason: "not in /api/trades" },
  status: "booked",
  order_id: null,
  rowNo: 11,
  ...over,
});

describe("TRD: popover, paging and filters", () => {
  it("the popover shows Reverse disabled until Y is typed, and Edit TP/SL disabled with a reason", () => {
    const base = { row: trade(), readOnly: false, reversing: false, message: "", onReverseText: () => undefined, onReverse: () => undefined, onClose: () => undefined };
    const out = html(<TradeDetailPanel {...base} reverseText="" />);
    expect(out).toContain("Trade 7");
    expect(out).toMatch(/<button[^>]*disabled[^>]*>Reverse<\/button>/);
    expect(out).toMatch(/<button[^>]*disabled[^>]*>Edit TP\/SL<\/button>/);
    expect(out).toContain("No order on this trade");
    const typed = html(<TradeDetailPanel {...base} reverseText="Y" />);
    expect(typed).not.toMatch(/<button[^>]*disabled[^>]*>Reverse<\/button>/);
  });

  it("numbers rows from 11 and shows the MORE footer only from the footer prop", () => {
    const out = html(<TradesPanel state={{ kind: "default" }} rows={[trade()]} footer={<span>Page 1 of 2 · 100 rows MORE</span>} />);
    expect(out).toContain("11) ");
    expect(out).toContain("MORE");
  });

  it("filters by order id and pages at 83 rows", () => {
    const rows = [trade({ order_id: "9" }), trade({ id: "8", order_id: null })];
    expect(filterKind(rows, "orders").map((r) => r.id)).toEqual(["7"]);
    expect(filterKind(rows, "trades").map((r) => r.id)).toEqual(["8"]);
    expect(filterKind(rows, "all")).toHaveLength(2);
    expect(PAGE_SIZE).toBe(83);
  });

  it("uses a security link only when the API gives a ticker", () => {
    const withTicker = toTradeRow({ id: 1, account: "a", instrument_id: 3, ticker: "MSFT", side: "buy", quantity: "1", price: "1", fees: "0", currency: "USD", trade_date: "2026-12-04", settle_date: null, fx_to_usd: null, fx_source: null, note: null });
    const without = toTradeRow({ id: 2, account: "a", instrument_id: 3, side: "buy", quantity: "1", price: "1", fees: "0", currency: "USD", trade_date: "2026-12-04", settle_date: null, fx_to_usd: null, fx_source: null, note: null });
    expect(withTicker.ticker).toBe("MSFT");
    expect(without.ticker).toBeUndefined();
  });
});

describe("WL: TAG, typed-Y delete, filter and sort menu", () => {
  it("parses WL TAG with exactly one tag", () => {
    expect(parseArg("TAG MSFT ai")).toEqual({ op: "TAG", ticker: "MSFT", tags: ["ai"] });
    expect(parseArg("TAG MSFT")).toBeNull();
  });

  it("the delete confirmation keeps Remove disabled until the text is exactly Y", () => {
    const base = { ticker: "NVDA", busy: false, onText: () => undefined, onConfirm: () => undefined, onCancel: () => undefined };
    expect(html(<DeleteConfirm {...base} text="" />)).toMatch(/<button[^>]*disabled[^>]*>Remove<\/button>/);
    expect(html(<DeleteConfirm {...base} text="y" />)).toMatch(/<button[^>]*disabled[^>]*>Remove<\/button>/);
    expect(html(<DeleteConfirm {...base} text="Y" />)).not.toMatch(/<button[^>]*disabled[^>]*>Remove<\/button>/);
    expect(html(<DeleteConfirm {...base} text="" />)).toContain("Type Y to remove NVDA");
  });

  it("the Watchlist panel takes the Filter and Sort menu", () => {
    const out = html(<WatchlistPanel state={{ kind: "default" }} rows={[]} menu={[{ label: "Filter by tag…", onSelect: () => undefined }]} />);
    expect(out).toContain("Watchlist ▾");
    expect(out).toContain("Watchlist is empty");
  });
});

describe("PORT: menus and model marks", () => {
  it("states the grouping and closed-position choice on the Holdings panel", () => {
    const data = { rows: [], totals: { mv_usd: { status: "unavailable", reason: "x" }, day_pnl_usd: { status: "unavailable", reason: "x" }, total_pnl_usd: { status: "unavailable", reason: "x" } }, as_of: "" } as unknown as Parameters<typeof HoldingsPanel>[0]["data"];
    const out = html(<HoldingsPanel state={{ kind: "default" }} data={data} group="currency" closed />);
    expect(out).toContain("Group by currency");
    expect(out).toContain("closed positions shown");
  });

  it("allocation shows the header for the chosen basis", () => {
    expect(html(<AllocationPanel state={{ kind: "unavailable", reason: "API route not built yet (HTTP 404)" }} by="currency" />)).toContain("Allocation by Currency (%)");
  });

  it("a model mark keeps its value and shows an M suffix with a tooltip", () => {
    const col: Column<{ v: Val<string> }>[] = [
      { key: "name", label: "Security", field: () => asVal("NVDA"), format: (s) => s },
      { key: "last", label: "Last", field: (r) => r.v, format: (s) => s },
    ];
    const v: Val<string> = { status: "ok", value: "231.40", source: "model", as_of: "2026-12-04", flags: ["model_mark"] };
    const out = html(<DataTable caption="t" columns={col} rows={[{ v }]} />);
    expect(out).toContain("231.40 M");
    expect(out).toContain('title="Model mark">231.40 M</td>');
    expect(asVal("x").status).toBe("ok");
  });
});
