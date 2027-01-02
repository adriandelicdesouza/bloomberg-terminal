import { lazy } from "react";

// The code table (commands.md, "Code table"). Pages attach their component when they land.
import type { CodeEntry, Registry } from "./registry";
import type { Command, RouteCtx } from "./route";
import { nearestExpiry, nextExpiry, nextSide } from "../pages/security/opt/keys";
import { resetView, storedDates, toChain, toggleAxis, toggleExp, toPrices } from "../pages/security/surf/keys";

const CCY_CODE_RE = /^(EUR|GBP|AUD|NZD|USD|CAD|CHF|JPY|SEK|NOK|MXN|CNY|HKD|SGD)$/;
const FX_PAIR_RE = /^(EUR|GBP|AUD|NZD|USD|CAD|CHF|JPY|SEK|NOK|MXN|CNY|HKD|SGD){2}$/;
const secContext = (r: RouteCtx) => {
  if (r.kind !== "security") return "";
  const sym = r.sec.toUpperCase();
  if (FX_PAIR_RE.test(sym) || CCY_CODE_RE.test(sym)) return `${sym} Curncy`;
  return `${r.sec}${r.sec.includes(" ") ? "" : " US"} Equity`;
};
const fixed = (text: string) => () => text;

const FX_BARS = ["15M", "1H", "4H", "1D"];
const VOLS_SORT: Record<string, true> = { SYMBOL: true, LAST: true, IV30: true, IVR: true, IVP: true, RICH: true, TERM: true, SKEW: true, HV20: true, IVHV: true, EXP: true, ASOF: true };
const ECO_TABS = ["Inflation", "Labour", "Growth", "Energy", "Canada", "Markets"];
const ECO_RANGES = ["1Y", "5Y", "10Y", "MAX"];
const FX_RANGES = ["1W", "1M", "3M", "1Y"];

/** `ACK NN` / `DEL NN` (or the bulk word): a local key the page acts on; anything else names the range. */
function rowLocal(prefix: string, value: string, first: number, last: number, hint: string, all?: string): Command {
  const v = value.toUpperCase();
  if (all !== undefined && v === all) return { kind: "local", key: `${prefix}:all` };
  const n = /^\d+$/.test(v) ? Number(v) : Number.NaN;
  return n >= first && n <= last ? { kind: "local", key: `${prefix}:${n}` } : { kind: "error", message: hint };
}

/** The current global route with query keys set (null deletes one). Only a global page takes query commands. */
function pageQuery(r: RouteCtx, patch: Record<string, string | null>): Command {
  if (r.kind !== "global") return { kind: "error", message: "This command needs a global page" };
  const q = new URLSearchParams(r.query);
  for (const [k, v] of Object.entries(patch)) {
    if (v === null) q.delete(k);
    else q.set(k, v);
  }
  return { kind: "nav", route: { kind: "global", code: r.code, arg: r.arg, query: q.toString() } };
}

/** The next value of a list-valued query key, wrapping; a missing key counts as the fallback. */
function nextOf(list: string[], r: RouteCtx, key: string, fallback: string): string {
  const cur = r.kind === "global" ? (new URLSearchParams(r.query).get(key) ?? fallback) : fallback;
  return list[(list.indexOf(cur) + 1) % list.length] ?? fallback;
}

/** `KEY <WORD>` for a word from a fixed list; anything else is an error that names the choices. */
function pageWord(r: RouteCtx, key: string, list: string[], hint: string, value: string): Command {
  const v = value.toUpperCase();
  return list.includes(v) ? pageQuery(r, { [key]: v }) : { kind: "error", message: hint };
}

const hintOnly = (message: string) => () => ({ kind: "info", message }) as Command;

type Base = Omit<CodeEntry, "hints" | "strip" | "status" | "milestone"> &
  Partial<Pick<CodeEntry, "hints" | "strip" | "status" | "milestone">>;

function entry(e: Base): CodeEntry {
  return { hints: [], strip: "portfolio", status: "live", milestone: "M3", ...e };
}

export const SURF_SUBTABS = [
  { n: 1, label: "Vol Table", key: "3.1" },
  { n: 2, label: "3D Surface", key: "3.2" },
  { n: 3, label: "Smile", key: "3.3" },
  { n: 4, label: "Term", key: "3.4" },
  { n: 5, label: "Skew", key: "3.5" },
  { n: 6, label: "Forwards", key: "3.6" },
  { n: 7, label: "Dividends", key: "3.7" },
  { n: 8, label: "Prices", key: "3.8" },
];

export const CODES: CodeEntry[] = [
  entry({
    code: "VAL",
    scope: "security",
    tab: 1,
    tabLabel: "Valuation",
    title: "Valuation",
    context: secContext,
    strip: "quote",
    help: "Valuation: engine value, belief band, audit",
    hints: [
      { key: "2", text: "options", command: "2" },
      { key: "3", text: "vol surface", command: "3" },
      { key: "GP", text: "price graph", command: "GP" },
    ],
    page: lazy(() => import("../pages/security/val/ValPage")),
  }),
  entry({
    code: "OPT",
    scope: "security",
    tab: 2,
    tabLabel: "Options",
    title: "Options",
    context: secContext,
    strip: "quote",
    help: "Option chain",
    hints: [
      { key: "X", text: "next expiry", command: "X" },
      { key: "C", text: "calls/puts", command: "C" },
      { key: "3", text: "vol surface", command: "3" },
      { key: "31-93", text: "contract", command: "31" },
    ],
    pageKeys: [
      { key: "X", label: "next expiry", run: nextExpiry },
      { key: "C", label: "calls/puts/both", run: nextSide },
      { key: "0", label: "nearest expiry", run: nearestExpiry },
    ],
    page: lazy(() => import("../pages/security/opt/OptPage")),
  }),
  entry({
    code: "SURF",
    scope: "security",
    tab: 3,
    tabLabel: "Vol Surface",
    title: "Vol Surface",
    context: secContext,
    strip: "quote",
    subtabs: SURF_SUBTABS,
    help: "Implied volatility surface",
    hints: [
      { key: "C", text: "chain", command: "C" },
      { key: "P", text: "price", command: "P" },
      { key: "M", text: "moneyness / delta", command: "M" },
      { key: "E", text: "listed / tenors", command: "E" },
      { key: "0", text: "reset view", command: "0" },
      { key: "T", text: "stored dates", command: "T" },
    ],
    pageKeys: [
      { key: "C", label: "chain", run: toChain },
      { key: "P", label: "price", run: toPrices },
      { key: "M", label: "moneyness / delta", run: toggleAxis },
      { key: "E", label: "listed / tenors", run: toggleExp },
      { key: "0", label: "reset view", run: resetView },
      { key: "T", label: "stored dates", run: storedDates },
    ],
    page: lazy(() => import("../pages/security/surf/SurfPage")),
  }),
  entry({
    code: "DES",
    scope: "security",
    tab: 4,
    tabLabel: "Description",
    title: "Description",
    context: secContext,
    strip: "quote",
    help: "Company description",
    hints: [
      { key: "5", text: "financials", command: "5" },
      { key: "6", text: "ownership", command: "6" },
      { key: "GEO", text: "map", command: "GEO" },
    ],
    page: lazy(() => import("../pages/security/des/DesPage")),
  }),
  entry({
    code: "FA",
    scope: "security",
    tab: 5,
    tabLabel: "Financials",
    title: "Financials",
    context: secContext,
    strip: "quote",
    help: "Financial statements from filings",
    hints: [
      { key: "Q", text: "annual / quarterly", command: "Q" },
      { key: "S", text: "statement", command: "S" },
    ],
    pageKeys: [
      { key: "Q", label: "Annual or quarterly", run: () => ({ kind: "local", key: "Q" }) },
      { key: "S", label: "Statement filter", run: () => ({ kind: "local", key: "S" }) },
      { key: "Y", label: "5 or 10 years", run: () => ({ kind: "local", key: "Y" }) },
      { key: "F", label: "Data flags", run: () => ({ kind: "local", key: "F" }) },
    ],
    page: lazy(() => import("../pages/security/fa/FaPage")),
  }),
  entry({
    code: "FILINGS",
    scope: "security",
    title: "SEC Filings",
    context: secContext,
    strip: "quote",
    help: "10-K, 10-Q and 8-K filings with EDGAR links",
    page: lazy(() => import("../pages/security/filings/FilingsPage")),
  }),
  entry({
    code: "OWN",
    scope: "security",
    tab: 6,
    tabLabel: "Ownership",
    title: "Ownership",
    context: secContext,
    strip: "quote",
    help: "13F holders, insiders, short interest",
    hints: [
      { key: "5", text: "financials", command: "5" },
      { key: "11-60", text: "holder filing", command: "11" },
    ],
    page: lazy(() => import("../pages/security/own/OwnPage")),
  }),
  entry({
    code: "GP",
    scope: "security",
    title: "Price Graph",
    context: secContext,
    strip: "quote",
    help: "Price graph",
    hints: [
      { key: "L", text: "line", command: "L" },
      { key: "K", text: "candles", command: "K" },
      { key: "V", text: "volume", command: "V" },
    ],
    pageKeys: [
      { key: "L", label: "Line chart", run: () => ({ kind: "local", key: "L" }) },
      { key: "K", label: "Candles", run: () => ({ kind: "local", key: "K" }) },
      { key: "V", label: "Show volume", run: () => ({ kind: "local", key: "V" }) },
      { key: "0", label: "Reset view", run: () => ({ kind: "local", key: "0" }) },
    ],
    page: lazy(() => import("../pages/security/gp/GpPage")),
  }),
  entry({
    code: "DCF",
    scope: "security",
    title: "DCF What-if",
    context: secContext,
    strip: "quote",
    help: "Classic DCF what-if: editable inputs, WACC preview (results from the API, nothing stored)",
    page: lazy(() => import("../pages/security/dcf/DcfPage")),
  }),
  entry({
    code: "PORT",
    scope: "global",
    title: "Portfolio Overview",
    context: fixed("Portfolio USD"),
    help: "Portfolio overview; PORT 2 Stats, 3 History, 4 Checks",
    exportable: true,
    pageTabs: [
      { n: 1, label: "Holdings" },
      { n: 2, label: "Stats" },
      { n: 3, label: "History" },
      { n: 4, label: "Checks" },
    ],
    page: lazy(() => import("../pages/port/PortPage")),
  }),
  entry({
    code: "RBAL",
    scope: "global",
    title: "Rebalance (read only)",
    context: fixed("Portfolio USD"),
    help: "Sharpe-improvement proposal for the holdings. Read only: nothing is booked",
    page: lazy(() => import("../pages/port/PortRebalance")),
  }),
  entry({
    code: "TRD",
    scope: "global",
    title: "Trades and Orders",
    context: fixed("Portfolio USD"),
    help: "Book trades, manage orders",
    exportable: true,
    subtitle: fixed("MANUAL ENTRY · TP / SL WARNINGS PAUSED"),
    page: lazy(() => import("../pages/trd/TrdPage")),
  }),
  entry({
    code: "WL",
    scope: "global",
    title: "Watchlist",
    context: fixed("Portfolio USD"),
    help: "Watchlist; WL ADD <TICKER>, WL DEL <TICKER>",
    exportable: true,
    args: { text: "ADD <TICKER> or DEL <TICKER>", check: (a) => a.length === 0 || (a.length === 2 && (a[0] === "ADD" || a[0] === "DEL")) },
    page: lazy(() => import("../pages/wl/WlPage")),
  }),
  entry({
    code: "FX",
    scope: "global",
    title: "FX Research",
    context: fixed("EURUSD Curncy"),
    help: "Forex research",
    pageKeys: [
      { key: "B", label: "bar size", run: (r) => pageQuery(r, { bars: nextOf(FX_BARS, r, "bars", "1H") }) },
      { key: "0", label: "reset zoom", run: (r) => pageQuery(r, { z: String(Date.now()) }) },
      { key: "BARS", label: "bar size", run: hintOnly("BARS 15M, 1H, 4H or 1D"), arg: (v, r) => pageWord(r, "bars", FX_BARS, "BARS 15M, 1H, 4H or 1D", v) },
      { key: "RANGE", label: "range", run: hintOnly("RANGE 1W, 1M, 3M or 1Y"), arg: (v, r) => pageWord(r, "range", FX_RANGES, "RANGE 1W, 1M, 3M or 1Y", v) },
    ],
    page: lazy(() => import("../pages/fx/FxPage")),
  }),
  entry({
    code: "RATES",
    scope: "global",
    title: "Rates and Curves",
    context: fixed("US Rates"),
    help: "Treasury curves and key rates",
    pageKeys: [
      { key: "W", label: "compare 1W", run: (r) => pageQuery(r, { compare: "1W" }) },
      { key: "M", label: "compare 1M", run: (r) => pageQuery(r, { compare: "1M" }) },
      { key: "Y", label: "compare 1Y", run: (r) => pageQuery(r, { compare: "1Y" }) },
      { key: "0", label: "reset comparison", run: (r) => pageQuery(r, { compare: null }) },
    ],
    page: lazy(() => import("../pages/rates/RatesPage")),
  }),
  entry({
    code: "WIRP",
    scope: "global",
    title: "Rate Probabilities",
    context: fixed("Fed Funds"),
    help: "Fed rate probabilities",
    pageKeys: [
      { key: "K", label: "Kalshi only", run: (r) => pageQuery(r, { venues: "kalshi" }) },
      { key: "Y", label: "Polymarket only", run: (r) => pageQuery(r, { venues: "polymarket" }) },
      { key: "B", label: "both venues", run: (r) => pageQuery(r, { venues: null }) },
    ],
    page: lazy(() => import("../pages/wirp/WirpPage")),
  }),
  entry({
    code: "PRED",
    scope: "global",
    title: "Prediction Markets",
    context: fixed("Markets"),
    help: "Prediction markets",
    pageKeys: [
      { key: "F", label: "Fed category", run: (r) => pageQuery(r, { category: "fed" }) },
      { key: "I", label: "economics category", run: (r) => pageQuery(r, { category: "economics" }) },
      { key: "A", label: "all categories", run: (r) => pageQuery(r, { category: null }) },
      { key: "CATEGORY", label: "category", run: hintOnly("CATEGORY ALL, FED, ECONOMICS, RATES or FX"), arg: (v, r) => pageWord(r, "category", ["ALL", "FED", "ECONOMICS", "RATES", "FX"], "CATEGORY ALL, FED, ECONOMICS, RATES or FX", v) },
      { key: "VENUE", label: "venue", run: hintOnly("VENUE ALL, KALSHI or POLYMARKET"), arg: (v, r) => pageWord(r, "venue", ["ALL", "KALSHI", "POLYMARKET"], "VENUE ALL, KALSHI or POLYMARKET", v) },
      { key: "CLOSING", label: "closing within", run: hintOnly("CLOSING 1W, 1M or ALL"), arg: (v, r) => pageWord(r, "closing", ["1W", "1M", "ALL"], "CLOSING 1W, 1M or ALL", v) },
      { key: "MORE", label: "more rows", run: (r) => pageQuery(r, { more: `${new URLSearchParams(r.kind === "global" ? r.query : "").get("more") ?? ""}x` }) },
    ],
    page: lazy(() => import("../pages/pred/PredPage")),
  }),
  entry({
    code: "ECO",
    scope: "global",
    title: "Economic Data",
    context: fixed("Economics"),
    help: "Economic data; ECO <SERIES>",
    args: { text: "<SERIES>", check: (a) => a.length <= 1 },
    pageTabs: ECO_TABS.map((label, i) => ({ n: i + 1, label })),
    pageKeys: [
      { key: "R", label: "next range", run: (r) => pageQuery(r, { range: nextOf(ECO_RANGES, r, "range", "5Y") }) },
      { key: "0", label: "reset zoom", run: (r) => pageQuery(r, { z: String(Date.now()) }) },
      { key: "RANGE", label: "range", run: hintOnly("RANGE 1Y, 5Y, 10Y or MAX"), arg: (v, r) => pageWord(r, "range", ECO_RANGES, "RANGE 1Y, 5Y, 10Y or MAX", v) },
      { key: "MORE", label: "more rows", run: (r) => pageQuery(r, { more: `${new URLSearchParams(r.kind === "global" ? r.query : "").get("more") ?? ""}x` }) },
      { key: "V", label: "vintage picker", run: () => ({ kind: "local", key: "V" }) as Command },
    ],
    page: lazy(() => import("../pages/eco/EcoPage").then((m) => ({ default: m.EcoPage }))),
  }),
  entry({
    code: "HEAT",
    scope: "global",
    title: "Market Heatmap",
    context: fixed("S&P 500"),
    help: "S&P 500 heatmap by market cap and 1D change",
    page: lazy(() => import("../pages/heat/HeatPage").then((m) => ({ default: m.HeatPage }))),
  }),
  entry({
    code: "VOLS",
    scope: "global",
    title: "Vol Screener",
    context: fixed("Markets"),
    help: "Vol rich/cheap screener",
    exportable: true,
    pageKeys: [
      { key: "R", label: "Only rich", run: () => ({ kind: "nav", route: { kind: "global", code: "VOLS", query: "filter=rich" } }) },
      { key: "H", label: "Only cheap", run: () => ({ kind: "nav", route: { kind: "global", code: "VOLS", query: "filter=cheap" } }) },
      { key: "A", label: "All", run: () => ({ kind: "nav", route: { kind: "global", code: "VOLS", query: "" } }) },
      { key: "SORT", label: "sort by column", run: hintOnly("SORT SYMBOL, LAST, IV30, IVR, IVP, RICH, TERM, SKEW, HV20, IVHV, EXP or ASOF"), arg: (v, r) => pageWord(r, "sort", Object.keys(VOLS_SORT), "SORT SYMBOL, LAST, IV30, IVR, IVP, RICH, TERM, SKEW, HV20, IVHV, EXP or ASOF", v) },
      { key: "UNIVERSE", label: "universe", run: hintOnly("UNIVERSE ALL, HOLDINGS, WATCHLIST or BOTH"), arg: (v, r) => pageWord(r, "universe", ["ALL", "HOLDINGS", "WATCHLIST", "BOTH"], "UNIVERSE ALL, HOLDINGS, WATCHLIST or BOTH", v) },
    ],
    page: lazy(() => import("../pages/vols/VolsPage").then((m) => ({ default: m.VolsPage }))),
  }),
  entry({
    code: "CAL",
    scope: "global",
    title: "Catalyst Calendar",
    context: fixed("Calendar"),
    help: "Catalyst calendar; CAL [PORT|WL|MACRO] [7D|30D|90D]",
    exportable: true,
    args: {
      text: "[ALL|PORT|WL|MACRO] [7D|30D|90D]",
      check: (a) => a.length <= 2 && a.every((t) => ["ALL", "PORT", "WL", "MACRO", "7D", "30D", "90D"].includes(t)),
    },
    hints: [
      { key: "SCOPE", text: "all / port / wl / macro", command: "SCOPE" },
      { key: "WINDOW", text: "7d / 30d / 90d", command: "WINDOW" },
      { key: "KIND", text: "category", command: "KIND" },
      { key: "11-93", text: "open target", command: "11" },
    ],
    pageKeys: [
      { key: "A", label: "all scopes", run: (r) => pageQuery(r, { scope: "ALL" }) },
      { key: "P", label: "portfolio only", run: (r) => pageQuery(r, { scope: "PORT" }) },
      { key: "W", label: "watchlist only", run: (r) => pageQuery(r, { scope: "WL" }) },
      { key: "M", label: "macro only", run: (r) => pageQuery(r, { scope: "MACRO" }) },
      { key: "SCOPE", label: "scope", run: hintOnly("SCOPE ALL, PORT, WL or MACRO"), arg: (v, r) => pageWord(r, "scope", ["ALL", "PORT", "WL", "MACRO"], "SCOPE ALL, PORT, WL or MACRO", v) },
      { key: "WINDOW", label: "window", run: hintOnly("WINDOW 7D, 30D or 90D"), arg: (v, r) => pageWord(r, "window", ["7D", "30D", "90D"], "WINDOW 7D, 30D or 90D", v) },
      { key: "KIND", label: "category", run: hintOnly("KIND ALL, EXPIRY, FOMC, PRED, DIV or FILING"), arg: (v, r) => pageWord(r, "kind", ["ALL", "EXPIRY", "FOMC", "PRED", "DIV", "FILING"], "KIND ALL, EXPIRY, FOMC, PRED, DIV or FILING", v) },
      { key: "MORE", label: "more rows", run: (r) => pageQuery(r, { more: `${new URLSearchParams(r.kind === "global" ? r.query : "").get("more") ?? ""}x` }) },
    ],
    page: lazy(() => import("../pages/cal/CalPage").then((m) => ({ default: m.CalPage }))),
  }),
  entry({
    code: "GEO",
    scope: "global",
    aliases: ["GIS"],
    title: "GIS Map",
    context: fixed("Geo"),
    help: "GIS map",
    // Single-character page keys: + and - zoom, 0 resets the view, L focuses the layers.
    pageKeys: [
      { key: "+", label: "zoom in", run: () => ({ kind: "local", key: "+" }) as Command },
      { key: "-", label: "zoom out", run: () => ({ kind: "local", key: "-" }) as Command },
      { key: "0", label: "reset view", run: () => ({ kind: "local", key: "0" }) as Command },
      { key: "L", label: "layers", run: () => ({ kind: "local", key: "L" }) as Command },
    ],
    page: lazy(() => import("../pages/geo/GeoPage").then((m) => ({ default: m.GeoPage }))),
  }),
  entry({
    code: "JOBS",
    scope: "global",
    title: "Scheduler and Health",
    context: fixed("System"),
    help: "Jobs and data health",
    page: lazy(() => import("../pages/jobs/JobsPage").then((m) => ({ default: m.JobsPage }))),
  }),
  entry({
    code: "OPAY",
    scope: "global",
    title: "Option payoff",
    context: fixed("Options"),
    help: "Option payoff at expiry for up to four legs",
    page: lazy(() => import("../pages/opay/OpayPage").then((m) => ({ default: m.OpayPage }))),
  }),
  entry({ code: "MKT", scope: "global", title: "Market Overview", context: fixed("Markets"), help: "Market overview: indices, movers, sectors", page: lazy(() => import("../pages/mkt/MktPage")) }),
  entry({
    code: "HOME",
    scope: "global",
    title: "Home",
    context: fixed("Home"),
    help: "Modular home: portfolio, watchlist, movers, news, alerts, jobs",
    page: lazy(() => import("../pages/home/HomePage")),
  }),
  entry({ code: "HELP", scope: "global", title: "Command Codes", context: fixed("System"), help: "This list", page: lazy(() => import("../pages/help/HelpPage")) }),
  entry({
    code: "SET",
    scope: "global",
    title: "Settings",
    context: fixed("System"),
    help: "Settings (also 96)",
    subtitle: fixed("THIS BROWSER ONLY · NOTHING HERE CHANGES THE SERVER"),
    page: lazy(() => import("../pages/set/SetPage")),
  }),
  entry({
    code: "ALRT",
    scope: "global",
    title: "Alerts",
    context: fixed("System"),
    help: "Alerts: rules, events, ACK and new rules",
    exportable: true,
    tickerArg: true,
    hints: [
      { key: "ACK NN", text: "acknowledge", command: "ACK" },
      { key: "DEL NN", text: "delete rule", command: "DEL" },
      { key: "1-4", text: "new rule", command: "1" },
    ],
    pageKeys: [
      { key: "ACK", label: "acknowledge event (11-59) or ALL", run: hintOnly("ACK NN acknowledges an event (11-59), or ACK ALL"), arg: (v) => rowLocal("ack", v, 11, 59, "ACK NN acknowledges an event (11-59), or ACK ALL", "ALL") },
      { key: "DEL", label: "delete rule (61-89)", run: hintOnly("DEL NN deletes a rule (61-89) after Y"), arg: (v) => rowLocal("del", v, 61, 89, "DEL NN deletes a rule (61-89) after Y") },
      { key: "Y", label: "confirm delete", run: () => ({ kind: "local", key: "Y" }) as Command },
      { key: "SHOW", label: "event filter", run: hintOnly("SHOW ALL or SHOW UNACK"), arg: (v, r) => pageWord(r, "show", ["ALL", "UNACK"], "SHOW ALL or SHOW UNACK", v) },
    ],
    page: lazy(() => import("../pages/alrt/AlrtPage")),
  }),
  entry({
    code: "NEWS",
    scope: "both",
    title: "News",
    context: fixed("Markets"),
    help: "News; NEWS <query>, <TICKER> NEWS",
    exportable: true,
    strip: "quote",
    subtitle: (r) => `HEADLINES · GDELT + RSS · ${r.kind === "security" ? r.sec : r.kind === "global" && r.arg ? r.arg : "ALL"}`,
    hints: [
      { key: "NEWS <query>", text: "search", command: "NEWS" },
      { key: "<TICKER> NEWS", text: "headlines", command: "NEWS" },
      { key: "11-93", text: "open article", command: "11" },
    ],
    pageKeys: [{ key: "S", label: "source filter", run: () => ({ kind: "local", key: "S" }) as Command }],
    page: lazy(() => import("../pages/news/NewsPage")),
    args: { text: "<query>", check: () => true },
  }),
  entry({
    code: "AI",
    scope: "global",
    title: "AI Drafts",
    context: fixed("System"),
    help: "AI drafts: approve, reject or edit (drafts only)",
    hints: [
      { key: "A", text: "approve", command: "A" },
      { key: "R", text: "reject", command: "R" },
      { key: "E", text: "edit", command: "E" },
      { key: "N", text: "next", command: "N" },
    ],
    // Single-character page keys act on the open draft. Approve and reject need Y afterwards.
    pageKeys: [
      { key: "A", label: "approve the open draft", run: () => ({ kind: "local", key: "A" }) as Command },
      { key: "R", label: "reject the open draft", run: () => ({ kind: "local", key: "R" }) as Command },
      { key: "E", label: "edit then approve", run: () => ({ kind: "local", key: "E" }) as Command },
      { key: "N", label: "next draft", run: () => ({ kind: "local", key: "N" }) as Command },
      { key: "Y", label: "confirm approve or reject", run: () => ({ kind: "local", key: "Y" }) as Command },
    ],
    page: lazy(() => import("../pages/ai/AiPage").then((m) => ({ default: m.AiPage }))),
  }),
];

export function registerAll(reg: Registry): void {
  for (const e of CODES) if (!reg.lookup(e.code)) reg.register(e);
}
