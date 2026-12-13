// #596: sorting the Vol Screener by IV30 must not throw on values formatted as "24.5%".
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ShellContext, type ShellApi } from "../../shell/context";
import { VolsView, volsRowMap, type RichCheapRow } from "./VolsPage";

const stubApi: ShellApi = {
  run: () => undefined,
  route: { kind: "global", code: "VOLS", query: "" },
  setRows: () => undefined,
  setExport: () => undefined,
  setQuery: () => undefined,
  setFields: () => undefined,
};
const withShell = (el: React.ReactElement) => <ShellContext.Provider value={stubApi}>{el}</ShellContext.Provider>;

const ok = (value: string) => ({ status: "ok" as const, value, source: "test", as_of: "2026-12-12" });
const na = { status: "unavailable" as const, reason: "not supplied by the source" };

function row(symbol: string, iv30: string | null): RichCheapRow {
  const v = (x: string | null) => (x === null ? na : ok(x));
  return {
    symbol,
    as_of: "2026-12-12",
    last: v("100.00"),
    iv30: v(iv30),
    ivr: v("50"),
    ivp: v("50"),
    rich_cheap: ok("Fair"),
    term_30_90: v("1.0"),
    skew_25d: v("2.0"),
    hv20: v("20.0"),
    iv_hv: v("1.2"),
    exp_move_1m: v("0.05"),
  } as unknown as RichCheapRow;
}

describe("VolsView IV30 sort", () => {
  it("sorts by IV30 numerically and renders percentages without throwing", () => {
    const rows = [row("AAA", "0.095"), row("BBB", "0.245"), row("CCC", null), row("DDD", "1.0025")];
    const html = renderToStaticMarkup(withShell(<VolsView rows={rows} asOf="2026-12-12" filter="all" universe="all" sortWord="IV30" />));
    expect(html).toContain("24.5%");
    expect(html).toContain("100.2%");
    expect(html).toContain("9.5%");
    // Descending: 100.25 before 24.5 before 9.5; n/a last.
    expect(html.indexOf("DDD")).toBeLessThan(html.indexOf("BBB"));
    expect(html.indexOf("BBB")).toBeLessThan(html.indexOf("AAA"));
    expect(html.indexOf("AAA")).toBeLessThan(html.indexOf("CCC"));
  });
});

describe("VOLS row numbers (issue 602)", () => {
  it("maps 11.. to each name's SURF page", () => {
    const m = volsRowMap([row("AAPL", "20"), row("MSFT", "30")]);
    expect(Object.keys(m)).toEqual(["11", "12"]);
    expect(m[12]).toEqual({ kind: "nav", route: { kind: "security", sec: "MSFT", func: "SURF", query: "" } });
  });
});
