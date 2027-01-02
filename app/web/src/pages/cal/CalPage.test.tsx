import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { CalendarResponse } from "../../api/schema.gen";
import { registerAll } from "../../codes/codes";
import { Registry } from "../../codes/registry";
import { resolve } from "../../codes/resolve";
import { ShellContext, type ShellApi } from "../../shell/context";
import { CalView, calRowMap, calendarCsv, filterCalendarEvents, formatDte, parseCalRoute } from "./CalPage";

afterEach(() => vi.restoreAllMocks());

function makeRegistry(): Registry {
  const r = new Registry();
  registerAll(r);
  return r;
}

const SAMPLE_BODY: CalendarResponse = {
  status: "ok",
  reason: null,
  scope: "all",
  window: "30d",
  as_of_date: "2027-01-02",
  window_start: "2026-12-03",
  window_end: "2027-02-01",
  events: [
    {
      id: "filing-1",
      event_date: "2026-12-28",
      days_to_event: -5,
      category: "filing",
      scope_tags: ["port"],
      symbol: "AAPL",
      title: "AAPL 10-K filed",
      detail: "Filed 10-K · material XBRL restatement detected",
      confidence: "confirmed",
      flags: ["10-K", "RESTATEMENT"],
      target_command: "AAPL FILINGS",
      linked_code: "FILINGS",
      source: "sec-edgar",
      as_of: "2026-12-28T12:00:00Z",
    },
    {
      id: "opt-pos-1",
      event_date: "2027-01-05",
      days_to_event: 3,
      category: "option_expiry",
      scope_tags: ["port"],
      symbol: "AAPL",
      title: "AAPL270105C00200000 option expiry",
      detail: "LONG 2 · ITM (spot 205.00 vs 200.00C)",
      confidence: "confirmed",
      flags: ["ITM", "AUTO_EXERCISE"],
      target_command: "AAPL OPT",
      linked_code: "OPT",
      source: "chain",
      as_of: "2027-01-02T00:00:00Z",
    },
    {
      id: "fomc-1",
      event_date: "2027-01-20",
      days_to_event: 18,
      category: "fomc",
      scope_tags: ["macro"],
      symbol: "FOMC",
      title: "FOMC rate decision (2027-01-20)",
      detail: "Cut 25.0% · Hold 70.0% · Hike 5.0% · venue gap 10.0 pts",
      confidence: "confirmed",
      flags: ["GAP"],
      target_command: "WIRP",
      linked_code: "WIRP",
      source: "kalshi,polymarket",
      as_of: "2027-01-02T00:00:00Z",
    },
    {
      id: "filing-est-1",
      event_date: "2027-01-28",
      days_to_event: 26,
      category: "filing",
      scope_tags: ["wl"],
      symbol: "MSFT",
      title: "MSFT est. next periodic filing",
      detail: "Estimated window 2027-01-21..2027-02-04 from 3 prior filings (91d median cadence)",
      confidence: "estimated",
      flags: ["ESTIMATED"],
      target_command: "MSFT FILINGS",
      linked_code: "FILINGS",
      source: "SEC cadence (3 filings)",
      as_of: "2026-10-29",
    },
  ],
  categories: [
    { category: "option_expiry", label: "Option Expiries", status: "ok", count: 1, reason: null },
    { category: "fomc", label: "FOMC Meetings", status: "ok", count: 1, reason: null },
    { category: "pred", label: "Prediction Closes", status: "unavailable", count: 0, reason: "no prediction-market close deadlines stored in econ.pred_markets" },
    { category: "dividend", label: "Dividends & Corp Actions", status: "empty", count: 0, reason: "no ex-dividend or corporate action dates in 30d window" },
    { category: "filing", label: "SEC Filings", status: "ok", count: 2, reason: null },
  ],
};

describe("CAL command resolution and route parsing", () => {
  const reg = makeRegistry();

  it("resolves CAL, CAL PORT, CAL WL, CAL MACRO, and CAL 7D/30D/90D from the command bar", () => {
    const onPort = { route: { kind: "global" as const, code: "PORT", query: "" } };
    expect(resolve("CAL", onPort, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "CAL", arg: undefined, query: "" } });
    expect(resolve("CAL PORT", onPort, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "CAL", arg: "PORT", query: "" } });
    expect(resolve("CAL WL", onPort, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "CAL", arg: "WL", query: "" } });
    expect(resolve("CAL MACRO", onPort, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "CAL", arg: "MACRO", query: "" } });
    expect(resolve("CAL 7D", onPort, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "CAL", arg: "7D", query: "" } });
    expect(resolve("CAL 30D", onPort, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "CAL", arg: "30D", query: "" } });
    expect(resolve("CAL 90D", onPort, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "CAL", arg: "90D", query: "" } });
    expect(resolve("CAL BOGUS", onPort, reg)?.kind).toBe("error");
  });

  it("supports page-local SCOPE, WINDOW, and KIND commands without shadowing global PORT/WL", () => {
    const onCal = { route: { kind: "global" as const, code: "CAL", query: "" } };
    expect(resolve("SCOPE WL", onCal, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "CAL", arg: undefined, query: "scope=WL" } });
    expect(resolve("WINDOW 90D", onCal, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "CAL", arg: undefined, query: "window=90D" } });
    expect(resolve("KIND FOMC", onCal, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "CAL", arg: undefined, query: "kind=FOMC" } });
    expect(resolve("PORT", onCal, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "PORT", arg: undefined, query: "" } });
    expect(resolve("WL", onCal, reg)).toEqual({ kind: "nav", route: { kind: "global", code: "WL", arg: undefined, query: "" } });
  });

  it("parses route args and query overrides into scope, window, kind, and shown", () => {
    expect(parseCalRoute({ kind: "global", code: "CAL", arg: "PORT 7D", query: "" })).toEqual({ scope: "port", window: "7d", kind: "all", shown: 83 });
    expect(parseCalRoute({ kind: "global", code: "CAL", arg: "PORT", query: "scope=MACRO&window=90D&kind=FOMC&more=x" })).toEqual({
      scope: "macro",
      window: "90d",
      kind: "fomc",
      shown: 166,
    });
  });
});

describe("CalView rendering, row-number dispatch, and CSV export", () => {
  it("renders confirmed vs estimated rows, category statuses, and row numbers 11+", () => {
    const html = renderToStaticMarkup(<CalView body={SAMPLE_BODY} />);
    expect(html).toContain("11)");
    expect(html).toContain("14)");
    expect(html).toContain("CONFIRMED");
    expect(html).toContain("ESTIMATED");
    expect(html).toContain("RESTATEMENT");
    expect(html).toContain("AUTO_EXERCISE");
    expect(html).toContain("no prediction-market close deadlines stored");
    expect(html).toContain("no ex-dividend or corporate action dates in 30d window");
    expect(formatDte("0")).toBe("TODAY");
    expect(formatDte("3")).toBe("+3d");
    expect(formatDte("-5")).toBe("-5d");
  });

  it("filters by category and maps rows 11-93 to security and macro commands", () => {
    const fomcOnly = filterCalendarEvents(SAMPLE_BODY.events, "fomc");
    expect(fomcOnly).toHaveLength(1);
    const map = calRowMap(SAMPLE_BODY.events);
    expect(map[11]).toEqual({ kind: "lookup", ticker: "AAPL", exch: undefined, func: "FILINGS", sub: undefined, label: "AAPL" });
    expect(map[12]).toEqual({ kind: "lookup", ticker: "AAPL", exch: undefined, func: "OPT", sub: undefined, label: "AAPL" });
    expect(map[13]).toEqual({ kind: "nav", route: { kind: "global", code: "WIRP", arg: undefined, query: "" } });
    expect(map[14]).toEqual({ kind: "lookup", ticker: "MSFT", exch: undefined, func: "FILINGS", sub: undefined, label: "MSFT" });
  });

  it("renders empty state cleanly without crashing when no events exist", () => {
    const emptyBody: CalendarResponse = {
      ...SAMPLE_BODY,
      events: [],
    };
    const html = renderToStaticMarkup(<CalView body={emptyBody} />);
    expect(html).toContain("No catalysts in 30d window for scope all");
  });

  it("produces RFC-4180 CSV via calendarCsv for 95) Export", () => {
    const csv = calendarCsv(SAMPLE_BODY.events);
    expect(csv).toContain("Date,D-Day,Type,Symbol,Catalyst,Detail,Status,Flags,Go,Source\r\n");
    expect(csv).toContain("2026-12-28,-5,FILING,AAPL,AAPL 10-K filed");
    expect(csv).toContain("2027-01-28,26,FILING,MSFT,MSFT est. next periodic filing");
    expect(csv).toContain("ESTIMATED");
  });

  it("renders cleanly inside ShellContext", () => {
    const shell: ShellApi = {
      run: () => undefined,
      route: { kind: "global", code: "CAL", query: "" },
      setRows: () => undefined,
      setExport: () => undefined,
      setQuery: () => undefined,
      setFields: () => undefined,
    };
    const html = renderToStaticMarkup(
      <ShellContext.Provider value={shell}>
        <CalView body={SAMPLE_BODY} />
      </ShellContext.Provider>,
    );
    expect(html).toContain("Catalyst Calendar");
  });
});
