import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Val } from "../api/val";
import { toCsv, csvField, exportFilename } from "./export";
import { PortfolioStrip, QuoteStrip, Subtitle, TitleBar, type PortfolioSummary, type QuoteData } from "./ChromeParts";
import { TradingSessions, computeTradingSessions } from "./TradingSessions";
import { SetPage } from "../pages/set/SetPage";

const noop = () => undefined;
const quote: QuoteData = {
  last: "231.40",
  change: "1.84",
  at: "2026-12-05T20:00:00Z",
  delay: "eod",
  bid: "231.38",
  ask: "231.42",
  bidVenue: "N",
  askVenue: "N",
  bidSize: "3",
  askSize: "5",
  volume: "1200",
  open: null,
  high: "233.00",
  low: "229.10",
  valueTraded: "11153000000",
};

describe("TitleBar", () => {
  it("keeps the three menu buttons with their command codes and the function block as h1", () => {
    const html = renderToStaticMarkup(
      <TitleBar context="AAPL US Equity" fn="Valuation" onBack={noop} onExport={noop} onSettings={noop} exportAvailable />,
    );
    expect(html).toContain('data-cmd="94"');
    expect(html).toContain('data-cmd="95"');
    expect(html).toContain('data-cmd="96"');
    expect(html).toContain('aria-label="Trading sessions"');
    expect(html).toContain("<h1");
    expect(html).toContain("Valuation");
    expect(html).not.toContain("disabled");
  });
  it("disables 95 when the page has no exportable table", () => {
    const html = renderToStaticMarkup(
      <TitleBar context="System" fn="Settings" onBack={noop} onExport={noop} onSettings={noop} exportAvailable={false} />,
    );
    expect(html).toMatch(/data-cmd="95"[^>]*disabled|disabled[^>]*data-cmd="95"/);
  });
});

describe("Subtitle", () => {
  it("shows the resolving marker while a company name is pending", () => {
    expect(renderToStaticMarkup(<Subtitle text="AAPL" resolving />)).toContain("[resolving…]");
    expect(renderToStaticMarkup(<Subtitle text="AAPL" />)).not.toContain("resolving");
  });
});

describe("QuoteStrip states", () => {
  it("loading shows labels and no values", () => {
    const html = renderToStaticMarkup(<QuoteStrip ticker="AAPL" exchange="US" currency="$" />);
    expect(html).toContain("At");
    expect(html).not.toContain("231.40");
  });
  it("unavailable shows the reason", () => {
    const q: Val<QuoteData> = { status: "unavailable", reason: "provider down" };
    expect(renderToStaticMarkup(<QuoteStrip ticker="AAPL" exchange="US" currency="$" quote={q} />)).toContain(
      "provider down",
    );
  });
  it("ok shows delayed or end-of-day times and never real-time, with n/a for missing fields", () => {
    const q: Val<QuoteData> = { status: "ok", value: quote, source: "test", as_of: "2026-12-05" };
    const html = renderToStaticMarkup(<QuoteStrip ticker="AAPL" exchange="US" currency="$" quote={q} />);
    expect(html).toContain("231.38");
    expect(html).toMatch(/\d{2}:\d{2}e/);
    expect(html.toLowerCase()).not.toContain("real-time");
    expect(html).toContain("n/a");
  });
  it("stale shows the STALE badge", () => {
    const q: Val<QuoteData> = { status: "stale", value: quote, source: "test", as_of: "2026-12-04", reason: "old" };
    expect(renderToStaticMarkup(<QuoteStrip ticker="AAPL" exchange="US" currency="$" quote={q} />)).toContain("STALE");
  });
});

describe("PortfolioStrip", () => {
  it("unavailable shows the reason and never a value", () => {
    const html = renderToStaticMarkup(<PortfolioStrip summary={{ status: "unavailable", reason: "API unreachable" }} />);
    expect(html).toContain("Portfolio unavailable: API unreachable");
  });

  const okSummary = (over: Partial<PortfolioSummary>): Val<PortfolioSummary> => ({
    status: "ok",
    source: "test",
    as_of: "2026-12-04",
    value: {
      nav: "1000.00", dayPnl: "1.00", dayPct: "0.10", totalPnl: "5.00", cash: "200.00",
      holdings: "800.00", other: "0.00", positions: "3", asOf: "2026-12-04",
      rates: [{ key: "EURUSD", value: { status: "ok", value: "1.08123", source: "FRED", as_of: "2026-12-04" } }],
      ...over,
    },
  });

  it("shows Holdings and Cash, hides a zero Other, and formats EURUSD as an FX rate", () => {
    const html = renderToStaticMarkup(<PortfolioStrip summary={okSummary({})} />);
    expect(html).toContain("Holdings");
    expect(html).toContain("800.00");
    expect(html).not.toContain("Other");
    expect(html).toContain("1.0812");
    expect(html).not.toContain("1.08%");
  });

  it("shows a non-zero Other component explicitly", () => {
    const html = renderToStaticMarkup(<PortfolioStrip summary={okSummary({ other: "12.34", holdings: "787.66" })} />);
    expect(html).toContain("Other");
    expect(html).toContain("12.34");
  });
});

describe("CSV export", () => {
  it("quotes fields that contain commas, quotes or line breaks", () => {
    expect(csvField("plain")).toBe("plain");
    expect(csvField('a,"b"')).toBe('"a,""b"""');
    expect(toCsv({ header: ["sym", "px"], rows: [["AAPL", "231.40"]] })).toBe("sym,px\r\nAAPL,231.40\r\n");
  });
  it("names the file after the page code and date, with unsafe characters replaced", () => {
    expect(exportFilename("PORT", "2026-12-07")).toBe("PORT-2026-12-07.csv");
    expect(exportFilename("SHOP CN", "2026-12-07")).toBe("SHOP-CN-2026-12-07.csv");
  });
});

describe("SET page", () => {
  it("never renders a token; shows Token: not set when none is stored", () => {
    const html = renderToStaticMarkup(
      <QueryClientProvider client={new QueryClient()}>
        <SetPage />
      </QueryClientProvider>,
    );
    expect(html).toContain("Token: not set");
    expect(html).toContain('aria-label="Time zone"');
    expect(html).toContain('aria-label="Number locale"');
    expect(html).toContain('aria-label="Base currency"');
    expect(html).toContain('aria-label="Refresh rate"');
    expect(html).toContain('aria-label="Theme"');
    expect(html).not.toContain('aria-label="Header colour"');
    expect(html).not.toContain('aria-label="Text colour"');
    expect(html).toContain('aria-label="Accent color"');
    expect(html).toContain('aria-label="Text color"');
    expect(html).toContain('href="https://github.com/adriandelicdesouza/bloomberg-terminal/blob/main/docs/spec/README.md"');
    expect(html).not.toContain(">unknown<");
    expect(html).toContain("11) Token");
    expect(html).toContain("12) Save");
    expect(html).toContain("13) Clear");
    expect(html).not.toMatch(/<input[^>]*type="password"[^>]*value="[^"]+"/);
  });
});

describe("QuoteStrip change", () => {
  it("shows the change to 2 decimals with a down arrow when the change is negative, even above the last close", () => {
    const quote = {
      status: "ok" as const,
      source: "test",
      as_of: "2026-12-10T23:32:00Z",
      value: {
        last: "164.99",
        change: "-6.77999878",
        at: "2026-12-10T23:32:00Z",
        delay: "delayed" as const,
        bid: null,
        ask: null,
        volume: "5472900",
        open: "166.00",
        high: "168.00",
        low: "164.55",
        valueTraded: "902973801.05",
      },
    };
    const out = renderToStaticMarkup(<QuoteStrip ticker="TGT" exchange="" currency="USD" quote={quote as never} />);
    expect(out).toContain("-6.78");
    expect(out).not.toContain("-6.77999878");
    expect(out).toContain("↓");
    expect(out).not.toContain("↑");
    expect(out).toContain("902,973,801.05");
  });
});

describe("TradingSessions", () => {
  it("computes PRE, REG, AFT, CLSD, and FX sessions in ET including holidays", () => {
    // 2026-05-26 is Tuesday (EDT = UTC-4)
    const pre = computeTradingSessions(new Date("2026-05-26T12:00:00Z")); // 08:00 ET
    expect(pre.etClock).toBe("08:00 ET");
    expect(pre.sessions.map((s) => [s.key, s.phase])).toEqual([
      ["EQ", "PRE"],
      ["OPT", "CLSD"],
      ["FX", "OPEN"],
    ]);

    const reg = computeTradingSessions(new Date("2026-05-26T14:30:00Z")); // 10:30 ET
    expect(reg.sessions.map((s) => [s.key, s.phase])).toEqual([
      ["EQ", "REG"],
      ["OPT", "REG"],
      ["FX", "OPEN"],
    ]);

    const aft = computeTradingSessions(new Date("2026-05-26T21:00:00Z")); // 17:00 ET
    expect(aft.sessions.map((s) => [s.key, s.phase])).toEqual([
      ["EQ", "AFT"],
      ["OPT", "CLSD"],
      ["FX", "OPEN"],
    ]);

    // Memorial Day 2026-05-25 at 12:00 ET -> EQ/OPT closed, FX open
    const holiday = computeTradingSessions(new Date("2026-05-25T16:00:00Z"));
    expect(holiday.sessions.map((s) => [s.key, s.phase])).toEqual([
      ["EQ", "CLSD"],
      ["OPT", "CLSD"],
      ["FX", "OPEN"],
    ]);

    // Saturday 2026-05-23 at 12:00 ET -> FX WKND
    const sat = computeTradingSessions(new Date("2026-05-23T16:00:00Z"));
    expect(sat.sessions.map((s) => [s.key, s.phase])).toEqual([
      ["EQ", "CLSD"],
      ["OPT", "CLSD"],
      ["FX", "WKND"],
    ]);
  });

  it("renders EQ, OPT, and FX session bars", () => {
    const html = renderToStaticMarkup(<TradingSessions now={new Date("2026-05-26T14:30:00Z")} />);
    expect(html).toContain("EQ");
    expect(html).toContain("OPT");
    expect(html).toContain("FX");
    expect(html).toContain("REG");
    expect(html).toContain("OPEN");
    expect(html).toContain("10:30 ET");
  });
});
