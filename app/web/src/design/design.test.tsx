import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { holdings, ok, stale, unavailable, warming, type HoldingRow } from "../fixtures/sample";
import { count, money, pctChg, price } from "../format";
import {
  Banner,
  DataTable,
  EmptyState,
  FormField,
  KeyHints,
  MAX_ROWS,
  menuKey,
  NumberedRow,
  Panel,
  Selector,
  sortRows,
  Toast,
  Toggle,
  UnavailableState,
  ValueCell,
  type Column,
} from "./index";

const html = (el: React.ReactElement) => renderToStaticMarkup(el);

describe("ValueCell", () => {
  it("default with sign colour and arrow", () => {
    const out = html(<ValueCell value={ok("1.84")} format={pctChg} arrow colour="sign" />);
    expect(out).toContain("+1.84%");
    expect(out).toContain("↑");
    expect(out).toContain('aria-label="up 1.84%"');
    expect(out).toContain("var(--text-up)");
  });
  it("negative and zero", () => {
    expect(html(<ValueCell value={ok("-2")} format={pctChg} colour="sign" />)).toContain("var(--text-down)");
    expect(html(<ValueCell value={ok("0")} format={pctChg} colour="sign" />)).toContain("var(--text-value)");
  });
  it("unavailable, warming up, stale", () => {
    const na = html(<ValueCell value={unavailable("provider down")} format={price} />);
    expect(na).toContain("n/a");
    expect(na).toContain('title="provider down"');
    expect(na).toContain("aria-describedby");
    expect(html(<ValueCell value={warming()} format={price} />)).toContain("warming up");
    const st = html(<ValueCell value={stale("231.4")} format={price} />);
    expect(st).toContain("231.40");
    expect(st).toContain("STALE");
  });
});

describe("Panel", () => {
  it("renders header, ▾ menu button and body", () => {
    const out = html(
      <Panel title="Holdings" menu={[{ label: "Export CSV", command: "95" }]}>
        <p>body</p>
      </Panel>,
    );
    expect(out).toMatch(/<h2[^>]*>Holdings<\/h2>/);
    expect(out).toContain('aria-haspopup="menu"');
    expect(out).toContain("body");
  });
  it("gives the ▾ menu button a roomy hit target and no header scroll container", () => {
    const out = html(<Panel title="Price" menu={[{ label: "SMA 20", command: "X" }]} />);
    const header = /<div data-panel-header[^>]*>/.exec(out)?.[0] ?? "";
    expect(header).not.toMatch(/overflow/);
    const btn = /<button[^>]*>/.exec(out)?.[0] ?? "";
    expect(btn).toContain("padding:0 8px");
    expect(btn).toContain("align-self:stretch");
  });
  it.each([
    [{ kind: "unavailable", reason: "GIS down", source: "geo" } as const, "Unavailable"],
    [{ kind: "unavailable", reason: "no flow", variant: "not_free" } as const, "Not available on free data"],
    [{ kind: "unavailable", reason: "20-F", variant: "non_us_filer" } as const, "No SEC filings — manual input"],
    [{ kind: "warming_up", reason: "37 days stored" } as const, "Warming up"],
    [{ kind: "empty", message: "No trades yet · type TRD" } as const, "No trades yet"],
    [{ kind: "error", status: 503, retryInS: 30 } as const, "Request failed: 503. Retrying in 30s."],
  ])("state %#", (state, text) => {
    const out = html(<Panel title="P" state={state} />);
    expect(out).toContain(text);
    expect(out).toContain("<h2");
  });
  it("loading shows nothing before 300 ms", () => {
    expect(html(<Panel title="P" state={{ kind: "loading" }} />)).not.toContain("Loading");
  });
});

describe("menu keyboard model", () => {
  it("arrows move, Enter selects, Esc closes", () => {
    let s = { open: false, index: 0 };
    [s] = menuKey(s, "Enter", 3);
    expect(s.open).toBe(true);
    [s] = menuKey(s, "ArrowDown", 3);
    [s] = menuKey(s, "ArrowDown", 3);
    [s] = menuKey(s, "ArrowDown", 3);
    expect(s.index).toBe(0); // wraps
    [s] = menuKey(s, "ArrowUp", 3);
    expect(s.index).toBe(2);
    const [closed, sel] = menuKey(s, "Enter", 3);
    expect(sel).toEqual({ type: "select", index: 2 });
    expect(closed.open).toBe(false);
    const [, esc] = menuKey({ open: true, index: 1 }, "Escape", 3);
    expect(esc).toEqual({ type: "close" });
  });
});

const columns: Column<HoldingRow>[] = [
  { key: "ticker", label: "Ticker", field: (r) => r.ticker, format: (s) => s, sortable: true, sortAs: "text" },
  { key: "qty", label: "Qty", field: (r) => r.qty, format: count, sortable: true },
  { key: "pnl", label: "P&L", field: (r) => r.pnl, format: money, sortable: true, colour: "sign" },
];

describe("DataTable", () => {
  it("renders a real table with scoped headers and sign colours", () => {
    const out = html(<DataTable columns={columns} rows={holdings} caption="Holdings" rowNumberStart={1} />);
    expect(out).toContain("<table");
    expect(out.match(/<th scope="col"/g)).toHaveLength(3);
    expect(out).toContain("01) AAPL");
    expect(out).toContain("1,234"); // money 0 dp, half-even of 1234.50
    expect(out).toContain("var(--text-down)");
    expect(out).toContain("n/a");
  });
  it("aria-sort on the sorted column and row numbers stay attached", () => {
    const out = html(
      <DataTable columns={columns} rows={holdings} caption="H" rowNumberStart={1} sort={{ key: "pnl", dir: "desc" }} onSort={() => undefined} />,
    );
    expect(out).toContain('aria-sort="descending"');
    const order = [...out.matchAll(/(\d\d)\) (\w+)/g)].map((m) => `${m[1]} ${m[2]}`);
    expect(order).toEqual(["01 AAPL", "04 TD", "02 MSFT", "03 SHOP"]); // n/a last
  });
  it("sortRows uses decimal order, not string order", () => {
    const rows = ["9", "10", "-1.5", "2.25"].map((q, i) => ({ row: { ticker: ok("X"), qty: ok(q), pnl: ok("0") }, n: i + 1 }));
    const qtyCol = columns[1] as Column<HoldingRow>;
    expect(sortRows(rows, qtyCol, "asc").map((r) => r.n)).toEqual([3, 4, 1, 2]);
    expect(sortRows(rows, qtyCol, "desc").map((r) => r.n)).toEqual([2, 1, 4, 3]);
  });
  it("500-row rule with MORE footer", () => {
    const many = Array.from({ length: 501 }, (_, i) => ({ ticker: ok(`T${i}`), qty: ok("1"), pnl: ok("0") }));
    const out = html(<DataTable columns={columns} rows={many} caption="Many" />);
    expect(out).toContain(`Showing ${MAX_ROWS} of 501 · type MORE`);
    expect(out.match(/<tr data-row/g)).toHaveLength(MAX_ROWS);
  });
  it("empty", () => {
    expect(html(<DataTable columns={columns} rows={[]} caption="E" emptyMessage="Watchlist is empty" />)).toContain(
      "Watchlist is empty",
    );
  });
});

describe("small components", () => {
  it("NumberedRow", () => {
    const out = html(
      <table>
        <tbody>
          <NumberedRow n={3} label="Holdings" href="/PORT" />
        </tbody>
      </table>,
    );
    expect(out).toContain('<a href="/PORT"');
    expect(out).toContain("03) Holdings");
  });
  it("KeyHints, Toggle, Selector", () => {
    expect(html(<KeyHints hints={[{ key: "M", text: "Moneyness", command: "M" }]} />)).toContain("<b");
    const on = html(<Toggle label="Match Scales" on command="S" />);
    expect(on).toContain("☑ Match Scales");
    expect(on).toContain('aria-pressed="true"');
    const dis = html(<Toggle label="Book" on={false} command="7" disabled="write token needed" />);
    expect(dis).toContain('aria-disabled="true"');
    const opts = [
      { value: "listed", label: "Listed Exp" },
      { value: "tenors", label: "Tenors" },
    ];
    const plain = html(<Selector label="Expiry" options={opts} value="tenors" command={(v) => `E ${v}`} variant="plain" />);
    expect(plain).toContain('role="radiogroup"');
    expect(plain).toContain("● Tenors");
    expect(html(<Selector label="Axis" options={opts} value="listed" command={(v) => v} variant="amber" />)).toContain(
      "Listed Exp ▾",
    );
  });
  it("FormField with error", () => {
    const out = html(<FormField n={2} label="Qty" name="qty" type="decimal" value="1.5" onChange={() => undefined} error="qty must be > 0" />);
    expect(out).toContain("2) Qty");
    expect(out).toContain('aria-invalid="true"');
    expect(out).toContain("qty must be &gt; 0");
    expect(out).toContain('inputMode="decimal"');
  });
  it("Banner, Toast, EmptyState, UnavailableState", () => {
    expect(html(<Banner text="Notifications paused (development)" />)).toContain('role="status"');
    expect(html(<Banner text="GIS unavailable" kind="problem" />)).toContain('role="alert"');
    expect(html(<Toast text="Trade 1042 booked" />)).toContain("Trade 1042 booked");
    expect(html(<EmptyState message="No positions" />)).toContain("No positions");
    expect(html(<UnavailableState reason="down" source="FRED" asOf="2026-12-05" />)).toContain(
      "Source: FRED · Last good: 2026-12-05",
    );
  });
});
