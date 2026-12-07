// Static render tests for the OPT and SURF panels (docs/spec/frontend/testing.md). Fixtures are
// labelled SAMPLE DATA (fixtures/sample.ts). Keys and registry wiring are tested as pure functions.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ok, unavailable, warming } from "../../fixtures/sample";
import { CODES } from "../../codes/codes";
import type { RouteCtx } from "../../codes/route";
import { ChainPanel, ModelInputsPanel, SummaryPanel, chainColumns, shortDate } from "./opt/OptPage";
import { nextExpiry, nextSide, nearestExpiry } from "./opt/keys";
import { expiryCache } from "./opt/expiries";
import { IvHvPanel, NotBuilt, TermPanel, VolTablePanel } from "./surf/panels";
import { RichCheapPanel } from "./surf/RichCheap";
import { Calculator } from "./surf/Calculator";
import { ControlRow, HeaderValue } from "./surf/SurfPage";
import { resetView, toChain, toggleAxis, toggleExp, toPrices } from "./surf/keys";
import type { ChainRow, InputRow } from "./shared/types";
import { requestState } from "./shared/state";
import { ApiError } from "../../api/client";

const html = (el: React.ReactElement) =>
  renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{el}</QueryClientProvider>);
const sec: RouteCtx = { kind: "security", sec: "AAPL US", func: "OPT", query: "" };
const surf = (query = "", sub?: string): RouteCtx => ({ kind: "security", sec: "AAPL US", func: "SURF", sub, query });

const row: ChainRow = {
  label: "230C",
  bid: ok("6.40"),
  ask: ok("6.55"),
  mid: ok("6.48"),
  model: ok("6.61"),
  iv: ok("23.2"),
  gap: ok("0.13"),
  delta: ok("0.53"),
  gamma: ok("0.027"),
  theta: ok("-0.13"),
  vega: ok("0.21"),
  quote_status: ok("ok"),
};
const rejected: ChainRow = { ...row, label: "220P", iv: unavailable("quote rejected"), quote_status: ok("rejected: spread above O11 limit") };

describe("OPT panels", () => {
  it("default: chain rows numbered from 31, contract links to the calculator, values formatted", () => {
    const out = html(<ChainPanel state={{ kind: "default" }} title="Chain 12/18/26 (12d) - Model vs Market" sec="AAPL US" rows={[row, rejected]} />);
    expect(out).toContain("31) ");
    expect(out).toContain(">230C</a>");
    expect(out).toContain('href="/AAPL%20US/SURF?calc=230C"');
    expect(out).toContain("6.48");
    expect(out).toContain("23.2%");
    expect(out).toContain("+0.1300");
    expect(out).toContain("rejected: spread above O11 limit");
    expect(out).toContain("n/a");
  });
  it("loading shows nothing before 300 ms and no sample values", () => {
    const out = html(<ChainPanel state={{ kind: "loading" }} title="Chain" sec="AAPL US" rows={[]} />);
    expect(out).not.toContain("230C");
    expect(out).not.toContain("SAMPLE");
  });
  it("unavailable shows the API reason, e.g. no approved chain source", () => {
    const out = html(
      <ChainPanel state={requestState({ isPending: false, isError: true, error: new ApiError(404, null, "x") }) ?? { kind: "loading" }} title="Chain" sec="AAPL US" rows={[]} />,
    );
    expect(out).toContain("Unavailable");
    expect(out).toContain("API route not available yet (HTTP 404)");
  });
  it("unavailable reason comes verbatim from the page state", () => {
    const out = html(<ChainPanel state={{ kind: "unavailable", reason: "No approved option-chain source" }} title="Chain" sec="AAPL US" rows={[]} />);
    expect(out).toContain("Unavailable · ".slice(0, 11));
    expect(out).toContain("No approved option-chain source");
  });
  it("empty chain says so", () => {
    expect(html(<ChainPanel state={{ kind: "default" }} title="Chain" sec="AAPL US" rows={[]} />)).toContain("No listed options for AAPL US");
  });
  it("model inputs and summary render their states", () => {
    const inputs: InputRow[] = [{ label: "Spot", value: ok("231.40"), source: "yfinance 16:00", as_of: "12/05" }];
    const out = html(<ModelInputsPanel state={{ kind: "default" }} inputs={inputs} />);
    expect(out).toContain("11) Spot");
    expect(out).toContain("231.40");
    expect(html(<SummaryPanel state={{ kind: "warming_up", reason: "needs 30 days" }} rows={[]} />)).toContain("needs 30 days");
  });
  it("every chain column is a Val column with a label", () => {
    const cols = chainColumns("AAPL US");
    expect(cols.map((c) => c.label)).toEqual(["Strike", "Bid", "Ask", "Mid", "Model", "IV", "Gap", "Delta", "Gamma", "Theta", "Vega", "Quote"]);
  });
  it("shortDate reads MM/DD/YY without Date arithmetic", () => {
    expect(shortDate("2026-12-18")).toBe("12/18/26");
    expect(shortDate("soon")).toBe("soon");
  });
});

describe("SURF panels", () => {
  it("3.1 vol table: unavailable shows the reason and no heatmap", () => {
    const out = html(<VolTablePanel state={{ kind: "unavailable", reason: "No chain snapshot stored yet" }} grid={undefined} axis="Moneyness" expMode="Tenors" />);
    expect(out).toContain("No chain snapshot stored yet");
    expect(out).toContain("Vol Table · Moneyness x Tenors");
  });
  it("3.1 vol table: default renders the heatmap with its aria label", () => {
    const grid = {
      status: "ok" as const,
      header: { iv30: ok("23.6"), iv_rank: warming(), iv_pctl: ok("47"), source: "yfinance chain", as_of: "12/06 16:15" },
      rows: ["1M"],
      cols: ["90", "100"],
      cells: [[ok("24.1"), ok("23.0")]],
      legend: { min: "20", max: "30" },
    };
    const out = html(<VolTablePanel state={{ kind: "default" }} grid={grid} axis="Moneyness" expMode="Tenors" />);
    expect(out).toContain("Implied volatility table");
  });
  it("term and IV vs realized panels: default and warming up", () => {
    const term = { status: "ok" as const, term: [{ tenor: "3M", years: null, iv: ok("23.9") }], smile: [{ x_label: "100", iv: ok("23.1") }], structure: ok("Contango"), ratio_3m_30d: ok("1.06"), spread_pts: ok("1.4") };
    const out = html(<TermPanel state={{ kind: "default" }} term={term} />);
    expect(out).toContain("23.90%");
    expect(out).toContain("Contango");
    const iv = html(<IvHvPanel state={{ kind: "default" }} data={{ status: "ok" as const, series: {}, measures: [{ label: "IV 30d ATM", value: warming("IV rank needs 1Y") }] }} />);
    expect(iv).toContain("IV 30d ATM");
    expect(iv).toContain("history starts at first stored snapshot");
  });
  it("unbuilt sub-tabs show an honest not-built state", () => {
    const out = html(<NotBuilt sub="3.5" />);
    expect(out).toContain("Not built yet");
    expect(out).toContain("issues 219, 220 and 221");
  });
  it("header values show warming up with its reason, never a made-up number", () => {
    expect(html(<HeaderValue label="IV rank" v={warming("IV rank needs 1Y of history; 37 days stored")} fmt={(s) => s} />)).toContain("warming up");
    expect(html(<HeaderValue label="IV30" v={unavailable("no chain")} fmt={(s) => s} />)).toContain("n/a");
    expect(html(<HeaderValue label="IV30" v={ok("23.6")} fmt={(s) => `${s}%`} />)).toContain("23.6%");
  });
  it("control row shows the source and the date selector", () => {
    const out = html(
      <ControlRow header={undefined} axis="mny" exp="tenors" side="mid" asof="" onAxis={() => undefined} onExp={() => undefined} onSide={() => undefined} onMatch={() => undefined} onStrikes={() => undefined} onDate={() => undefined} dates={["2026-12-05"]} strikes={false} match={true} />,
    );
    expect(out).toContain("Local Vol");
    expect(out).toContain("arbitrage-free");
    expect(out).toContain("2026-12-05");
  });
  it("rich/cheap: warming-up cells show warming up, rich is printed in words", () => {
    const rows = [
      { symbol: "AAPL", last: ok("100"), iv30: ok("23.6"), ivr: warming(), ivp: ok("47"), rich_cheap: ok("Rich"), term_30_90: ok("-1.4"), skew_25d: ok("2.1"), hv20: ok("21.9"), iv_hv: ok("1.08"), exp_move_1m: ok("5") },
    ];
    const out = html(<RichCheapPanel state={{ kind: "default" }} rows={rows} />);
    expect(out).toContain("61) ");
    expect(out).toContain("Rich");
    expect(out).toContain("warming up");
    expect(out).toContain('href="/AAPL%20US/SURF"');
  });
  it("calculator asks for inputs before anything is priced", () => {
    const out = html(<Calculator />);
    expect(out).toContain("Enter spot, strike, days, vol and rate to price.");
    expect(out).toContain("Options flow (sweeps, blocks) needs paid trade prints.");
    expect(out).toContain("Not available on free data");
  });
});

describe("keys", () => {
  it("M and E toggle their query value and keep the rest", () => {
    expect(toggleAxis(surf("exp=listed"))).toEqual({ kind: "nav", route: { ...surf("exp=listed"), query: "exp=listed&axis=delta" } });
    expect(toggleAxis(surf("axis=delta"))).toEqual({ kind: "nav", route: { ...surf("axis=delta"), query: "" } });
    expect(toggleExp(surf(""))).toMatchObject({ kind: "nav", route: { query: "exp=listed" } });
  });
  it("C opens the chain with the current expiry; P opens 3.8 Prices", () => {
    expect(toChain(surf("expiry=2026-12-18"))).toMatchObject({ kind: "nav", route: { func: "OPT", query: "expiry=2026-12-18" } });
    expect(toPrices(surf())).toMatchObject({ kind: "nav", route: { func: "SURF", sub: "3.8" } });
  });
  it("0 clears the view query", () => {
    expect(resetView(surf("axis=delta&asof=2026-12-05&calc=230C"))).toMatchObject({ kind: "nav", route: { query: "" } });
  });
  it("X steps through loaded expiries, from the nearest; says so when none are loaded", () => {
    expiryCache.dates = [];
    expect(nextExpiry(sec)).toEqual({ kind: "info", message: "No listed expiries loaded yet" });
    expiryCache.dates = ["2026-12-18", "2027-01-15"];
    expect(nextExpiry(sec)).toMatchObject({ kind: "nav", route: { query: "expiry=2027-01-15" } });
    expect(nextExpiry({ ...sec, query: "expiry=2027-01-15" })).toMatchObject({ kind: "nav", route: { query: "expiry=2026-12-18" } });
    expiryCache.dates = [];
  });
  it("C cycles both, calls, puts; 0 returns to the nearest expiry", () => {
    expect(nextSide(sec)).toMatchObject({ kind: "nav", route: { query: "type=calls" } });
    expect(nextSide({ ...sec, query: "type=puts" })).toMatchObject({ kind: "nav", route: { query: "" } });
    expect(nearestExpiry({ ...sec, query: "expiry=2027-01-15" })).toMatchObject({ kind: "nav", route: { query: "" } });
  });
});

describe("registry", () => {
  it("OPT and SURF register their pages, keys and hints", () => {
    const opt = CODES.find((e) => e.code === "OPT");
    const surfEntry = CODES.find((e) => e.code === "SURF");
    expect(opt?.page).toBeDefined();
    expect(surfEntry?.page).toBeDefined();
    expect(opt?.pageKeys?.map((k) => k.key)).toEqual(["X", "C", "0"]);
    expect(surfEntry?.pageKeys?.map((k) => k.key)).toEqual(["C", "P", "M", "E", "0", "T"]);
    expect(surfEntry?.subtabs?.map((s) => s.key)).toEqual(["3.1", "3.2", "3.3", "3.4", "3.5", "3.6", "3.7", "3.8"]);
    expect(surfEntry?.hints.length).toBe(6);
  });
});
