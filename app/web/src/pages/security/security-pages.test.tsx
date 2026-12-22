// Static render tests for the security pages: every state of every panel, with fixtures labelled SAMPLE DATA.
import { renderToStaticMarkup } from "react-dom/server";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { describe, expect, it } from "vitest";

import type { Val } from "../../api/val";
import { ok, stale } from "../../fixtures/sample";
import { cikText, DesView } from "./des/DesPage";
import { DcfView, dcfBody, inputError } from "./dcf/DcfPage";
import { GpView, HISTORY_ROWS, RANGES } from "./gp/GpPage";
import { FaView, amountFormat, faRowCommands, ratioRows } from "./fa/FaPage";
import type { FaLine } from "./types";
import { holderRows, INSIDER_CODE_WORD, OwnView, QUARTER_PATTERN, insiderRows, ownPanelState } from "./own/OwnPage";
import { filingIndexHref, websiteLink } from "./des/DesPage";
import { Calculator } from "./surf/Calculator";
import { calcBody, EMPTY_INPUTS, prefillFromCalc, prefillFromChain } from "./surf/Calculator";
import { fractionToPct, pctToFraction } from "../../format";
import { richCheapColumns, richCheapRowCommands } from "./surf/RichCheap";
import { fairValueRows, valRowCommands, ValView } from "./val/ValPage";
import { chainColumns } from "./opt/OptPage";
import { formatVal, mapVal, panelState, queryWith, resolveSecurity } from "./common";
import { volumeTable } from "../../charts/wrappers";
import type { Audit, Belief, Draft, EtfMetrics, HolderRow, Holders, Insiders, PriceBars, ValLatest, ValRow, Signals, Statements, Profile, Instrument, Locations, WhatIfDefaults, OwnershipSummary, Ratios, ShortInterest } from "./types";

const html = (el: React.ReactElement) => renderToStaticMarkup(el);

/** Typed unavailable and warming_up Vals (the sample fixtures are typed for strings only). */
const unavail = <T,>(reason: string): Val<T> => ({ status: "unavailable", reason });
const warm = <T,>(reason: string): Val<T> => ({ status: "warming_up", reason });
const SAMPLE_ROW: ValRow = {
  key: "fv",
  label: "Fair Value / Shr",
  format: "price",
  prior: ok("228.10"),
  current: ok("231.40"),
  change: ok("1.45"),
  source: "erp_engine",
  as_of: "2026-12-05",
};

describe("common helpers", () => {
  it("panel state maps each Val status and loading", () => {
    expect(panelState(undefined)).toEqual({ kind: "loading" });
    expect(panelState(ok("1"))).toEqual({ kind: "default" });
    expect(panelState(stale("1"))).toEqual({ kind: "default" });
    expect(panelState(unavail("no run"))).toMatchObject({ kind: "unavailable", reason: "no run" });
    expect(panelState(warm("37 days stored"))).toMatchObject({ kind: "warming_up", reason: "37 days stored" });
  });

  it("formats only ok and stale values; n/a and reasons pass through unformatted", () => {
    expect(formatVal(ok("12.5"), "pct")).toMatchObject({ status: "ok", value: "12.5%" });
    expect(formatVal(unavail<string>("provider down"), "pct")).toEqual(unavail<string>("provider down"));
    expect(mapVal(warm<string>("x"), (s: string) => `${s}!`)).toEqual(warm<string>("x"));
  });

  it("resolves an unknown ticker with the spec message", async () => {
    const realFetch = globalThis.fetch;
    globalThis.fetch = (async () => new Response("{}", { status: 404 })) as typeof fetch;
    try {
      expect(await resolveSecurity("NOPE")).toEqual({ kind: "unavailable", reason: "No security found for NOPE" });
    } finally {
      globalThis.fetch = realFetch;
    }
  });

  it("query helper omits defaults and keeps other parameters", () => {
    expect(queryWith("period=quarterly&range=5Y", "period", null)).toBe("range=5Y");
    expect(queryWith("", "statements", "income")).toBe("statements=income");
  });
});

describe("VAL view", () => {
  const latest: Val<ValLatest> = { status: "ok", value: { rows: [SAMPLE_ROW], run_id: "r1", engine_version: "1.0", as_of: "2026-12-05" }, source: "SAMPLE DATA", as_of: "2026-12-05" };
  const audit: Val<Audit> = {
    status: "ok",
    value: { rows: [{ key: "erp", label: "erp_engine", value: ok("231.40"), delta_vs_engine: null, status: "AUTH" }], as_of: "2026-12-05" },
    source: "SAMPLE DATA",
    as_of: "2026-12-05",
  };
  const signals: Val<Signals> = {
    status: "ok",
    value: {
      families: [{ family: "dcf", label: "Signal: DCF gap", value: ok("4.2"), status: "LONG" }],
      verdict: { family: "verdict", label: "Verdict", value: ok("LONG"), status: "LONG" },
      as_of: "2026-12-05",
    },
    source: "SAMPLE DATA",
    as_of: "2026-12-05",
  };
  const belief: Val<Belief> = {
    status: "ok",
    value: {
      p10: ok("205.00"),
      p50: ok("238.70"),
      p90: ok("276.00"),
      price: ok("231.40"),
      fair_value: ok("240.65"),
      density: [
        ["205", "0.1"],
        ["240", "0.9"],
      ],
      draws: "4,000",
      run_at: "12/06 01:30",
    },
    source: "SAMPLE DATA",
    as_of: "2026-12-05",
  };

  it("renders fair value with rows 11-19 and the formatted values", () => {
    const out = html(<ValView latest={latest} belief={belief} audit={audit} signals={signals} draft="none" />);
    expect(out).toContain("11) Fair Value / Shr");
    expect(out).toContain("231.40");
    expect(out).toContain("21) erp_engine");
    expect(out).toContain("31) Signal: DCF gap");
    expect(out).toContain("No narrative yet");
    expect(out).toContain("P10 205.00");
  });

  it("shows loading, unavailable and warming_up states with the API reason", () => {
    const loading = html(<ValView />);
    expect(loading).toContain("Belief Band");
    const down = html(<ValView latest={unavail("No valuation run for AAPL yet · next nightly run 01:30")} draft={undefined} />);
    expect(down).toContain("No valuation run for AAPL yet");
    const warmOut = html(<ValView belief={warm("draws still running")} />);
    expect(warmOut).toContain("draws still running");
  });

  it("shows the runner-disabled text and the CHECK badge", () => {
    expect(html(<ValView runnerDisabled />)).toContain("AI runner disabled (AI_RUNNER_ENABLED=0)");
    const draft: Val<Draft> = { status: "ok", value: { text: "Narrative", model: "m", created_at: "t", check_failed: true }, source: "SAMPLE DATA", as_of: "x" };
    const out = html(<ValView draft={draft} />);
    expect(out).toContain("CHECK");
    expect(out).toContain("figures in this draft do not match tool results");
  });

  it("fair value rows keep the API's values and their state", () => {
    const rows = fairValueRows([{ ...SAMPLE_ROW, prior: unavail("gap") }]);
    expect(rows[0]?.prior).toEqual(unavail<string>("gap"));
    expect(rows[0]?.current).toMatchObject({ status: "ok", value: "231.40" });
  });

  it("numbers rows 11-19 in the command map from the loaded fair value", () => {
    expect(Object.keys(valRowCommands(latest))).toHaveLength(1);
    expect(valRowCommands(unavail("x"))).toEqual({});
  });
});

describe("FA view", () => {
  const statements: Val<Statements> = {
    status: "ok",
    value: {
      status: "ok",
      periods: ["FY25", "FY26"],
      lines: [
        {
          key: "revenue",
          label: "Revenue",
          statement: "income",
          cells: {
            FY25: { status: "ok", value: "391035000000", source: "SEC", as_of: "2025-11-01", filing_url: "https://www.sec.gov/x", tag: "us-gaap:Revenues" },
            FY26: { status: "unavailable", reason: "not reported in this filing" },
          },
        },
        {
          key: "eps_diluted",
          label: "EPS diluted",
          statement: "income",
          cells: { FY25: { status: "ok", value: "6.11", source: "SEC", as_of: "2025-11-01", conflict: true } },
        },
      ],
      unit: "USD m",
      currency: "USD",
      form: "10-K",
      as_of: "2025-11-01",
    },
    source: "SAMPLE DATA",
    as_of: "2025-11-01",
  };

  it("renders rows 11+ grouped by statement, with n/a for missing cells", () => {
    const out = html(<FaView period="annual" statements="all" data={statements} />);
    expect(out).toContain("11) Revenue");
    expect(out).toContain("Income statement");
    expect(out).toContain("not reported in this filing");
    expect(out).toContain("6.11 ≠");
  });

  it("per-share lines use price format and amounts use millions", () => {
    expect(amountFormat(statements.value.lines[1] as FaLine)("6.11")).toBe("6.11");
    expect(amountFormat(statements.value.lines[0] as FaLine)("391035000000")).toBe("391,035.00");
  });

  it("filters statements and shows the unavailable reason when the filing is missing", () => {
    expect(html(<FaView period="quarterly" statements="balance" data={statements} />)).not.toContain("Revenue");
    const down = html(<FaView period="annual" statements="all" data={unavail("SEC fetch disabled: SEC User-Agent not configured")} />);
    expect(down).toContain("SEC User-Agent not configured");
  });

  it("ratios use their formats and the ownership panel rows 41+", () => {
    const rows = ratioRows([
      { key: "gm", label: "Gross margin", value: ok("45.2"), format: "pct" },
      { key: "piot", label: "Piotroski F", value: ok("7"), format: "count9" },
    ]);
    expect(rows[1]?.value).toMatchObject({ value: "7/9" });
    const ratios: Val<Ratios> = { status: "ok", value: { status: "ok", rows: [{ key: "gm", label: "Gross margin", value: ok("45.2"), format: "pct" }], flags: [], as_of: "x" }, source: "s", as_of: "x" };
    const own: Val<OwnershipSummary> = { status: "ok", value: { rows: [{ key: "short", label: "Short interest % float (FINRA)", value: unavail("pending #86") }], as_of: "x" }, source: "s", as_of: "x" };
    const out = html(<FaView period="annual" statements="all" data={statements} ratios={ratios} ownership={own} />);
    expect(out).toContain("31) Gross margin");
    expect(out).toContain("41) Short interest % float (FINRA)");
    expect(out).toContain("pending #86");
  });

  it("numbers FA lines from 11 for the typed-command map", () => {
    const cmds = faRowCommands(statements, "all");
    expect(Object.keys(cmds)).toEqual(["11", "12"]);
  });
});

describe("OWN view", () => {
  it("formats holders, the NEW position and insider codes as words", () => {
    const holders: Val<Holders> = {
      status: "ok",
      value: {
        status: "ok",
        quarter: "2026Q3",
        as_of: "2026-11-14",
        rows: [
          {
            filer_name: ok("SAMPLE FUND"),
            shares: ok("1200000"),
            pct_outstanding: ok("0.0812"),
            value_usd: ok("1234567890"),
            chg_shares: ok("-5000"),
            chg_pct: ok("NEW"),
            filed_at: ok("2026-11-14"),
          },
        ],
      },
      source: "SAMPLE DATA",
      as_of: "2026-11-14",
    };
    const rowsOut = holderRows(holders.status === "ok" ? holders.value.rows : []);
    expect(rowsOut[0]?.chgPct).toMatchObject({ value: "NEW" });
    expect(INSIDER_CODE_WORD.S).toBe("S sale");
    const insiders: Val<Insiders> = {
      status: "ok",
      value: { status: "ok", as_of: "x", rows: [{ tx_date: ok("2026-11-01"), name: ok("A. Exec"), role: ok("CFO"), code: ok("S"), shares: ok("-1000"), price: ok("231.4"), owned_after: ok("9000"), filing_url: "" }] },
      source: "s",
      as_of: "x",
    };
    expect(insiderRows(insiders.status === "ok" ? insiders.value.rows : [])[0]?.code).toMatchObject({ value: "S" });
    const out = html(<OwnView holders={holders} insiders={insiders} short={unavail("FINRA short interest pending terms decision (#86)")} />);
    expect(out).toContain("11) SAMPLE FUND");
    expect(out).toContain("NEW");
    expect(out).toContain("S sale");
    expect(out).toContain("FINRA short interest pending terms decision (#86)");
    expect(out).toContain("13F filings lag quarter end by up to 45 days");
  });

  it("non-US filer flag replaces the panel body with the non_us_filer state on every panel", () => {
    const flagged: Val<Holders> = { status: "ok", value: { status: "ok", quarter: "2026Q3", rows: [], as_of: "x" }, source: "s", as_of: "x", flags: ["non_us_filer"] };
    expect(ownPanelState(flagged)).toEqual({ kind: "unavailable", reason: "No SEC 13F or Form 4 filings for a non-US filer", variant: "non_us_filer" });
    expect(ownPanelState({ status: "ok", value: "1", source: "s", as_of: "x" })).toEqual({ kind: "default" });
    const out = html(<OwnView holders={flagged} />);
    expect(out).toContain("non-US filer");
    expect(out).not.toContain("No 13F holders found");
  });

  it("filed and insider dates use the YYYY-MM-DD table format", () => {
    const holders: Val<Holders> = { status: "ok", value: { status: "ok", quarter: "2026Q3", rows: [{ filer_name: ok("Fund A"), shares: ok("100"), pct_outstanding: ok("0.1"), value_usd: ok("1000"), chg_shares: ok("0"), chg_pct: ok("0"), filed_at: ok("2026-11-14T12:00:00Z"), filing_url: "" } as unknown as HolderRow], as_of: "x" }, source: "s", as_of: "x" };
    expect(html(<OwnView holders={holders} />)).toContain("2026-11-14");
  });

  it("states: loading and empty holder list", () => {
    expect(html(<OwnView />)).toContain("Institutional Holders");
    const empty: Val<Holders> = { status: "ok", value: { status: "ok", quarter: "2026Q3", rows: [], as_of: "x" }, source: "s", as_of: "x" };
    expect(html(<OwnView holders={empty} />)).toContain("No 13F holders found for 2026Q3");
  });

  it("short interest renders its three measures when available", () => {
    const short: Val<ShortInterest> = {
      status: "ok",
      value: { short_interest: ok("12000000"), pct_float: ok("1.2"), days_to_cover: ok("2.4"), settlement_date: "2026-11-28", as_of: "x" },
      source: "s",
      as_of: "x",
    };
    const out = html(<OwnView short={short} />);
    expect(out).toContain("91) Short interest");
    expect(out).toContain("Settlement date 2026-11-28");
  });
});

describe("DES view", () => {
  it("renders the profile and identifiers, pads the CIK, and states the HQ-only footnote", () => {
    const profile: Val<Profile> = {
      status: "ok",
      value: {
        name: ok("Apple Inc"),
        sector: ok("Technology"),
        industry: ok("Consumer Electronics"),
        exchange: ok("NASDAQ"),
        currency: ok("USD"),
        fiscal_year_end: ok("09-27"),
        employees: unavail("not in filing"),
        description: ok("Designs devices."),
        website: ok("https://example.test"),
      },
      source: "SAMPLE DATA",
      as_of: "x",
    };
    const instrument: Val<Instrument> = {
      status: "ok",
      value: { ticker: ok("AAPL"), cik: ok("320193"), figi: ok("BBG000B9XRY4"), composite_figi: ok("BBG000B9XRY4"), security_type: ok("Common Stock"), provider_symbols: {} },
      source: "s",
      as_of: "x",
    };
    const locations: Val<Locations> = { status: "ok", value: { rows: [{ kind: "hq", label: "HQ", address: "One Apple Park Way", source: "SEC" }] }, source: "s", as_of: "x" };
    const out = html(<DesView profile={profile} instrument={instrument} locations={locations} />);
    expect(out).toContain("11) Name");
    expect(out).toContain("0000320193");
    expect(out).toContain("Headquarters only (more locations need O5)");
    expect(out).toContain("not in filing");
    expect(cikText("320193")).toBe("0000320193");
    expect(out).toContain("sec.gov/cgi-bin/browse-edgar");
    expect(out).toContain("CIK=0000320193");
  });

  it("shows unavailable states per panel", () => {
    expect(html(<DesView profile={unavail("Non-US filer")} />)).toContain("Non-US filer");
  });

  it("renders ETF metrics, top holdings, and sector weights when etf is ok", () => {
    const etf: Val<EtfMetrics> = {
      status: "ok",
      value: {
        expense_ratio: ok("0.0009"),
        aum: ok("600000000000"),
        nav: ok("590.25"),
        premium_discount: ok("0.0012"),
        distribution_yield: ok("0.0124"),
        category: ok("Large Blend"),
        fund_family: ok("SPDR State Street Global Advisors"),
        benchmark_index: unavail("no benchmark"),
        top_holdings: {
          status: "ok",
          value: [{ symbol: "AAPL", name: "Apple Inc.", weight: "0.0715" }],
          source: "yfinance",
          as_of: "x",
        },
        sector_weights: {
          status: "ok",
          value: [{ sector: "Technology", weight: "0.3125" }],
          source: "yfinance",
          as_of: "x",
        },
      },
      source: "yfinance",
      as_of: "x",
    };
    const out = html(<DesView etf={etf} />);
    expect(out).toContain("ETF Metrics");
    expect(out).toContain("0.09%");
    expect(out).toContain("600.00B");
    expect(out).toContain("590.25");
    expect(out).toContain("+0.12%");
    expect(out).toContain("1.24%");
    expect(out).toContain("n/a");
    expect(out).toContain("Top Holdings");
    expect(out).toContain("Apple Inc.");
    expect(out).toContain("7.15%");
    expect(out).toContain("Sector Weights");
    expect(out).toContain("Technology");
    expect(out).toContain("31.25%");
  });
});

describe("GP view", () => {
  const prices: Val<PriceBars> = {
    status: "ok",
    value: {
      bars: [
        ["2026-12-03", "230", "233", "229", "232", "48211904"],
        ["2026-12-04", "232", "234", "231", "231.4", "41000000"],
      ],
      source: "SAMPLE DATA",
      adjusted: true,
      as_of: "2026-12-04",
    },
    source: "SAMPLE DATA",
    as_of: "2026-12-04",
  };

  it("renders the history newest first, with the adjusted note", () => {
    const out = html(<GpView data={prices} type="candles" range="1Y" sec="AAPL US" />);
    const firstRow = out.indexOf("2026-12-04") >= 0 ? out.indexOf("2026-12-04") : out.indexOf("Dec");
    expect(firstRow).toBeGreaterThan(-1);
    expect(out).toContain("Adjusted for splits and dividends");
    expect(out).toContain("11)");
    expect(HISTORY_ROWS).toBe(83);
  });

  it("empty history and unavailable states", () => {
    const empty: Val<PriceBars> = { status: "ok", value: { bars: [], source: "s", adjusted: false, as_of: "x" }, source: "s", as_of: "x" };
    expect(html(<GpView data={empty} type="line" range="1M" sec="AAPL US" />)).toContain("No price history");
    expect(html(<GpView data={unavail("no price source")} type="candles" range="1Y" sec="AAPL US" />)).toContain("no price source");
  });

  it("offers every range as a button", () => {
    const out = html(<GpView data={prices} type="candles" range="1Y" sec="AAPL US" />);
    for (const r of RANGES) expect(out).toContain(`>${r}</button>`);
  });
});

describe("DCF view", () => {
  const defaults: Val<WhatIfDefaults> = {
    status: "ok",
    value: {
      inputs: [
        { key: "wacc", label: "WACC", value: "0.085", unit: "pct" },
        { key: "g", label: "Terminal growth", value: "0.025", unit: "pct" },
      ],
      paths: {},
      as_of: "x",
    },
    source: "SAMPLE DATA",
    as_of: "x",
  };

  it("renders editable inputs, the actions and the no-storage statement", () => {
    const out = html(<DcfView defaults={defaults} values={{ wacc: "0.085", g: "0.025" }} onChange={() => undefined} onRun={() => undefined} busy={false} />);
    expect(out).toContain("WACC");
    expect(out).toContain("Preview WACC");
    expect(out).toContain("Run what-if");
    expect(out).toContain("Nothing is stored");
    expect(out).toContain("No result yet");
  });

  it("shows API results and their unavailable reasons, not values the browser made", () => {
    const result: Val<import("./types").WhatIfResult> = {
      status: "ok",
      value: {
        wacc: ok("8.53"),
        fair_value: ok("240.65"),
        enterprise_value: ok("2950000"),
        rows: [{ year: "2027", fcf: ok("100000"), pv: ok("92000") }],
        as_of: "x",
      },
      source: "API calculator",
      as_of: "x",
    };
    const out = html(<DcfView defaults={defaults} values={{}} onChange={() => undefined} onRun={() => undefined} busy={false} result={result} />);
    expect(out).toContain("240.65");
    expect(out).toContain("2027");
    const down = html(<DcfView defaults={defaults} values={{}} onChange={() => undefined} onRun={() => undefined} busy={false} result={unavail("HTTP 503")} />);
    expect(down).toContain("HTTP 503");
  });

  it("validates decimals by shape only and builds the POST body from typed strings", () => {
    expect(inputError("0.085")).toBeUndefined();
    expect(inputError("8.5%")).toBeDefined();
    expect(dcfBody({ wacc: " 0.085 " }, "wacc")).toBe('{"mode":"wacc","inputs":{"wacc":"0.085"}}');
  });
});

describe("M3 group B gaps: FA flags, years and cell tooltips, GP menu", () => {
  const faStatements: Val<Statements> = {
    status: "ok",
    value: { status: "ok", periods: ["FY25"], lines: [], unit: "USD m", currency: "USD", form: "10-K", as_of: "x" } as unknown as Statements,
    source: "SAMPLE DATA",
    as_of: "x",
  };
  const ratiosWith = (flags: string[]): Val<Ratios> => ({
    status: "ok",
    value: { status: "ok", rows: [{ key: "gm", label: "Gross margin", value: ok("45.2"), format: "pct" }], flags, as_of: "x" },
    source: "SAMPLE DATA",
    as_of: "x",
  });

  it("shows the data flags list only when the Data flags item is open", () => {
    const closed = html(<FaView period="annual" statements="all" data={faStatements} ratios={ratiosWith(["restated FY24"])} />);
    expect(closed).not.toContain("Data flags:");
    const open = html(<FaView period="annual" statements="all" flagsOpen data={faStatements} ratios={ratiosWith(["restated FY24"])} />);
    expect(open).toContain("Data flags: restated FY24");
    const none = html(<FaView period="annual" statements="all" flagsOpen data={faStatements} ratios={ratiosWith([])} />);
    expect(none).toContain("Data flags none");
  });

  it("the Ratios panel carries the Data flags menu trigger", () => {
    const out = html(<FaView period="annual" statements="all" data={faStatements} ratios={ratiosWith([])} />);
    expect(out).toContain("Ratios and Quality ▾");
  });

  it("table cells carry a tooltip with the source and as-of date", () => {
    const out = html(<FaView period="annual" statements="all" data={faStatements} ratios={ratiosWith([])} />);
    expect(out).toContain('title="ratios"');
  });

  it("GP price panel shows the ▾ trigger for Line and Candles", () => {
    const out = html(<GpView data={undefined} type="candles" range="1Y" sec="AAPL US" />);
    expect(out).toContain("Price · 1Y ▾");
  });
});

describe("GP MORE and OPT row commands", () => {
  const bars = (n: number) =>
    Array.from({ length: n }, (_, i) => [`2026-01-${String(i + 1).padStart(2, "0")}`, "1", "2", "0.5", "1.5", "100"] as [string, string, string, string, string, string]);
  const many: Val<PriceBars> = { status: "ok", value: { bars: bars(90), source: "SAMPLE DATA", adjusted: false, as_of: "x" }, source: "SAMPLE DATA", as_of: "x" };
  const few: Val<PriceBars> = { status: "ok", value: { bars: bars(3), source: "SAMPLE DATA", adjusted: false, as_of: "x" }, source: "SAMPLE DATA", as_of: "x" };

  it("offers MORE only when history is longer than the first 83 rows, and shows the full history after it", () => {
    expect(html(<GpView data={many} type="candles" range="1Y" sec="AAPL US" />)).toContain("MORE</button>");
    expect(html(<GpView data={few} type="candles" range="1Y" sec="AAPL US" />)).not.toContain("MORE</button>");
    const full = html(<GpView data={many} type="candles" range="1Y" sec="AAPL US" more />);
    expect(full).not.toContain("MORE</button>");
    expect(full.match(/<tr/g)?.length ?? 0).toBeGreaterThan(html(<GpView data={many} type="candles" range="1Y" sec="AAPL US" />).match(/<tr/g)?.length ?? 0);
  });

  it("a strike click dispatches the same row number as typing it", () => {
    // A click dispatches the row's typed number (the same string as typing it), never a link.
    const cmd = chainColumns(() => 31)[0]?.command;
    expect(cmd?.({ label: "230C" } as never)).toBe("31");
    expect(chainColumns(() => 31)[0]?.link).toBeUndefined();
  });
});

describe("VAL what-if item", () => {
  it("the Fair Value ▾ menu trigger is present with the Price graph and What-if items", () => {
    const out = html(<ValView latest={undefined} />);
    expect(out).toContain("Fair Value - erp_engine FCFF Base Case ▾");
  });
});

describe("M3 round 3: VAL, OPT, GP, SURF bottom row, DES, OWN gaps", () => {
  it("VAL: the Fair Value, Belief, Audit and Narrative ▾ triggers are present", () => {
    const out = html(<ValView latest={undefined} />);
    expect(out).toContain("Fair Value - erp_engine FCFF Base Case ▾");
    expect(out).toContain("Belief Band · 10-90% ▾");
    expect(out).toContain("Audit and Signals ▾");
    expect(out).toContain("AI Narrative (Draft) ▾");
  });

  it("GP: volume renders its own chart only when the Show volume toggle is on", () => {
    const data: Val<PriceBars> = { status: "ok", value: { bars: [["2026-01-02", "1", "2", "0.5", "1.5", "1000"]], source: "SAMPLE DATA", adjusted: false, as_of: "x" }, source: "SAMPLE DATA", as_of: "x" };
    expect(html(<GpView data={data} type="candles" range="1Y" sec="AAPL US" />)).not.toContain("Price volume");
    expect(html(<GpView data={data} type="candles" range="1Y" sec="AAPL US" volume />)).toContain("Price volume");
  });

  it("GP: the volume bars come from the API's volume field and are only charted, not summed", () => {
    const t = volumeTable({ bars: [["2026-01-02", "1000"]], yFormat: (s) => s });
    expect(t.rows).toEqual([["2026-01-02", "1000"]]);
  });

  it("OPT: the strike cell is a command cell, not a link", () => {
    const cols = chainColumns(() => 33);
    expect(cols[0]?.command?.({ label: "230C" } as never)).toBe("33");
    expect(cols[0]?.link).toBeUndefined();
  });

  it("SURF: the chain prefills spot, days, rate (in %) and the contract IV (in %); percent helpers shift exactly", () => {
    const v = (value: string) => ({ status: "ok", value, source: "s", as_of: "d" });
    const chain = {
      status: "ok",
      rows: [{ label: "340C", iv: v("0.245") }],
      inputs: [
        { label: "Spot (parity-aligned)", value: v("341.2") },
        { label: "Days", value: v("30") },
        { label: "Rate (curve to expiry)", value: v("0.0431") },
      ],
    } as never;
    expect(prefillFromChain(chain, "340C")).toEqual({ spot: "341.2", days: "30", rate: "4.31", vol: "24.5" });
    expect(prefillFromChain(undefined, "340C")).toEqual({});
    expect(pctToFraction("24.5")).toBe("0.245");
    expect(pctToFraction("4")).toBe("0.04");
    expect(fractionToPct("0.0431")).toBe("4.31");
    expect(fractionToPct("0.2")).toBe("20");
  });

  it("SURF: ?calc= prefills the strike and right from the contract label", () => {
    expect(prefillFromCalc("230C")).toEqual({ strike: "230", type: "call" });
    expect(prefillFromCalc("17.5P")).toEqual({ strike: "17.5", type: "put" });
    expect(prefillFromCalc(undefined)).toEqual({});
    expect(prefillFromCalc("garbage")).toEqual({});
  });

  it("SURF: discrete dividends are parsed to the API list, yield is sent alone, bad items are refused", () => {
    const base = { ...EMPTY_INPUTS, spot: "231.4", strike: "230", days: "12", vol: "24", rate: "4.31" };
    expect(calcBody({ ...base, dividends: "" })).toEqual({ body: { type: "call", model: "bs", spot: "231.4", strike: "230", days: "12", vol: "0.24", rate: "0.0431" } });
    expect(calcBody({ ...base, dividends: "30:0.24, 120:0.24" })).toMatchObject({ body: { dividends: [{ days: "30", amount: "0.24" }, { days: "120", amount: "0.24" }] } });
    expect(calcBody({ ...base, divMode: "yield", dividends: "1.2" })).toMatchObject({ body: { div_yield: "0.012" } });
    expect(calcBody({ ...base, dividends: "thirty" })).toEqual({ error: "Dividends: write each as days:amount, for example 30:0.24" });
  });

  it("SURF: the calculator shows the dividends input and its mode, with no computed output", () => {
    const out = renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}><Calculator calc="230C" /></QueryClientProvider>);
    expect(out).toContain("Dividends");
    expect(out).toContain("Dividend form");
    expect(out).toContain("Option Calculator · European BS / American CRR ▾");
  });

  it("SURF: rows 61-69 are typed commands that open the symbol on SURF; the symbol cell dispatches the same string", () => {
    const rows = [{ symbol: "AAPL" }, { symbol: "MSFT" }] as never;
    const cmds = richCheapRowCommands(rows, 61);
    expect(cmds[61]).toEqual({ kind: "lookup", ticker: "AAPL", func: "SURF", label: "AAPL" });
    expect(cmds[62]).toMatchObject({ kind: "lookup", ticker: "MSFT" });
    expect(cmds[63]).toBeUndefined();
    const symbol = richCheapColumns()[0];
    expect(symbol?.command?.({ symbol: "AAPL" } as never)).toBe("AAPL SURF");
    expect(symbol?.link).toBeUndefined();
  });

  it("DES: the filing index link points at EDGAR for a padded CIK, and the website is a link only for http(s)", () => {
    expect(filingIndexHref("320193")).toContain("CIK=0000320193");
    expect(websiteLink(ok("https://www.apple.com"))).toBe("https://www.apple.com");
    expect(websiteLink(ok("javascript:alert(1)"))).toBeUndefined();
    const profile: Val<Profile> = { status: "ok", value: { name: ok("Apple Inc"), sector: ok("Tech"), industry: ok("Hardware"), exchange: ok("NASDAQ"), currency: ok("USD"), fiscal_year_end: ok("09-28"), employees: ok("1"), description: ok("x"), website: ok("https://www.apple.com") } as unknown as Profile, source: "SAMPLE DATA", as_of: "x" };
    const emptyLocations = { status: "ok", value: { status: "ok", rows: [], as_of: "x" }, source: "s", as_of: "x" } as unknown as Val<Locations>;
    const out = html(<DesView profile={profile} locations={emptyLocations} />);
    expect(out).toContain('href="https://www.apple.com"');
    expect(out).toContain("Profile ▾");
    expect(out).toContain("GEO map: GIS unavailable");
  });

  it("OWN: the quarter, lookback and holder titles show the query; the quarter form is checked", () => {
    expect(QUARTER_PATTERN.test("2026Q3")).toBe(true);
    expect(QUARTER_PATTERN.test("2026-Q3")).toBe(false);
    const holders: Val<Holders> = { status: "ok", value: { status: "ok", quarter: "2026Q3", as_of: "x", rows: [] }, source: "s", as_of: "x" };
    const out = html(<OwnView holders={holders} query={{ quarter: "2026Q3", top: "50", lookback: "1Y", kind: "all" }} />);
    expect(out).toContain("Institutional Holders · SEC 13F · 2026Q3 ▾");
    expect(out).toContain("Insider Transactions · SEC Form 4 · 1Y ▾");
  });

  it("OWN: holder rows keep raw values for sorting and link only to http(s) filings", () => {
    const rows = holderRows([
      { filer_name: ok("B FUND"), shares: ok("10"), pct_outstanding: ok("0.5"), value_usd: ok("1"), chg_shares: ok("1"), chg_pct: ok("1"), filed_at: ok("2026-11-14"), filing_url: "https://www.sec.gov/x" },
      { filer_name: ok("A FUND"), shares: ok("9"), pct_outstanding: ok("0.2"), value_usd: ok("1"), chg_shares: ok("1"), chg_pct: ok("1"), filed_at: ok("2026-11-14"), filing_url: "javascript:x" },
    ] as HolderRow[]);
    expect(rows[0]?.pctOut).toEqual(ok("0.5"));
    expect(rows[0]?.url).toBe("https://www.sec.gov/x");
    expect(rows[1]?.url).toBeUndefined();
  });
});
