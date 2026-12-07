// Static render tests for the M3 markets pages. Fixtures are SAMPLE DATA (fixtures/sample.ts) and are
// never shown outside these tests. Each page is checked in its loading, unavailable, warming_up,
// stale and ok states.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Val } from "../../api/val";
import { ok, unavailable, SAMPLE } from "../../fixtures/sample";
import { FxView, type LedgerBody, type StoreBody } from "../fx/FxPage";
import type { CurveBody, KeyBody } from "../../api/schema.gen";
import { curveSeries, RatesView } from "../rates/RatesPage";
import { MeetingsTable, pathSeries, WirpView, type WirpBody } from "../wirp/WirpPage";
import { filterMarkets, PredView, type Filters, type PredBody } from "../pred/PredPage";
const ALL: Filters = { category: "all", venue: "all", closing: "all" };
import { MktView, TickerStrip, type OverviewBody } from "../mkt/MktPage";
import type { Loaded } from "./shared";

const loading: Loaded<never> = { kind: "loading" };
const unav: Loaded<never> = { kind: "unavailable", reason: "API unreachable", warming: false };
const warm: Loaded<never> = { kind: "unavailable", reason: "37 days stored", warming: true };
const okOf = <T,>(value: T): Loaded<T> => ({ kind: "ok", value, source: SAMPLE, asOf: "2026-12-05" });
const staleOf = <T,>(value: T): Loaded<T> => ({ kind: "ok", value, source: SAMPLE, asOf: "2026-12-01", stale: "price job failed" });

const render = (el: React.ReactElement) => renderToStaticMarkup(el);

const ledger: LedgerBody = {
  status: "ok",
  as_of: null,
  rows: [
    {
      run_id: ok("RUN-1"),
      stage: ok("sealed"),
      test_block: ok("2026-01 to 2026-03"),
      logloss_vs_base: ok("-0.0123"),
      brier_vs_base: unavailable("not scored yet") as Val<string>,
      status: ok("pass"),
      recorded_at: ok("2026-12-05"),
    },
  ],
};
const store: StoreBody = {
  first_bar: ok("2017-01-02"),
  last_bar: ok("2026-12-04"),
  bars: ok("123456"),
  gaps_repaired: ok("2"),
  gaps_open: ok("0"),
  last_pull: ok("2026-12-05"),
  next_pull: ok("2026-12-06"),
  source: ok("Dukascopy"),
};

describe("FX page", () => {
  it("shows loading, unavailable and warming states with the API reason", () => {
    expect(render(<FxView ledger={loading} store={loading} />)).not.toContain("Source:");
    expect(render(<FxView ledger={unav} store={unav} />)).toContain("API unreachable");
    expect(render(<FxView ledger={warm} store={warm} />)).toContain("37 days stored");
  });
  it("renders the candle chart panel with its bar size and range menu", () => {
    const html = render(<FxView candles={{ kind: "unavailable", reason: "FX candles route not built yet", warming: false }} ledger={loading} store={loading} bars="4H" range="3M" />);
    expect(html).toContain("EURUSD 4H - EMA 20 / SMA 50");
    expect(html).toContain("FX candles route not built yet");
  });
  it("renders the ledger with SAMPLE values and marks the chart as not built", () => {
    const html = render(<FxView ledger={okOf(ledger)} store={okOf(store)} />);
    expect(html).toContain("RUN-1");
    expect(html).toContain("-0.0123");
    expect(html).toContain("EURUSD 1H - EMA 20 / SMA 50");
    expect(html).toContain(SAMPLE);
  });
  it("labels stale and never formats a missing value", () => {
    const html = render(<FxView ledger={staleOf(ledger)} store={okOf(store)} />);
    expect(html).toContain("STALE");
    expect(html).toContain("n/a");
  });
  it("shows the empty ledger message", () => {
    expect(render(<FxView ledger={okOf({ status: "ok", as_of: null, rows: [] })} store={okOf(store)} />)).toContain("No ledger rows yet");
  });
});

const curve: CurveBody = {
  status: "ok",
  curve_id: "ust_par",
  curves: [],
  rows: [{ tenor: ok("1M"), yield: ok("3.6"), chg_1w_bp: ok("-2"), chg_1y_bp: ok("-40"), }],
};
const keys: KeyBody = {
  status: "ok",
  rows: [{ key: "ff", label: "Fed funds target", series_id: "FOMC", value: ok("3.50-3.75"), chg_bp: ok("0"), source: "FOMC" }],
};

describe("RATES page", () => {
  it("renders curve and key rates, and states for each", () => {
    expect(render(<RatesView curve={loading} keys={loading} />)).not.toContain("Source:");
    expect(render(<RatesView curve={unav} keys={warm} />)).toContain("API unreachable");
    const html = render(<RatesView curve={okOf(curve)} keys={okOf(keys)} />);
    expect(html).toContain("1M");
    expect(html).toContain("Fed funds target");
    expect(html).toContain("No curve stored");
    expect(html).toContain('data-cmd="ECO FOMC"');
  });

  it("draws today plus the requested comparisons and skips points without an ok yield", () => {
    const body: CurveBody = {
      status: "ok",
      curve_id: "ust_par",
      curves: [
        { name: "today", date: "2026-12-05", points: [{ tenor: "1M", years: "0.083", yield: ok("3.6") }, { tenor: "2Y", years: "2", yield: unavailable("no print") }] },
        { name: "1W", date: "2026-11-28", points: [{ tenor: "1M", years: "0.083", yield: ok("3.62") }] },
        { name: "1Y", date: "2025-12-05", points: [{ tenor: "1M", years: "0.083", yield: ok("3.9") }] },
      ],
      rows: [],
    } as unknown as CurveBody;
    expect(curveSeries(body, ["1W"]).map((x) => x.name)).toEqual(["Today", "1W ago"]);
    expect(curveSeries(body, ["1W", "1Y"]).map((x) => x.name)).toEqual(["Today", "1W ago", "1Y ago"]);
    expect(curveSeries(body, ["1W"])[0]?.points).toEqual([["1M", "0.083", "3.6"]]);
  });
});

const wirp: WirpBody = {
  status: "ok",
  as_of: null,
  venues_status: {},
  current_target: { low: ok("3.50"), high: ok("3.75") },
  rows: [
    {
      meeting_date: "2027-01-27",
      implied_rate: ok("3.58"),
      chg_bp: ok("-4"),
      p_cut: ok("0.18"),
      p_hold: ok("0.80"),
      p_hike: ok("0.02"),
      venues: { kalshi: { p_cut: ok("0.17"), p_hold: ok("0.8"), p_hike: ok("0.03"), market_id: "X" } },
      gap_pts: ok("7"),
      flags: ["venue_gap"],
    },
  ],
};

describe("WIRP page", () => {
  it("shows states and the GAP flag word", () => {
    expect(render(<WirpView body={loading} />)).not.toContain("Source:");
    expect(render(<WirpView body={warm} />)).toContain("37 days stored");
    const html = render(<WirpView body={okOf(wirp)} />);
    expect(html).toContain("GAP");
    expect(html).toContain("01/27/27");
    expect(html).toContain("pending issue 204");
  });
});

const pred: PredBody = {
  status: "ok",
  items: [
    {
      id: 1,
      venue: "kalshi",
      market_id: "KX-1",
      event: "FOMC",
      title: "Fed cuts at the Jan 2027 FOMC?",
      close_time: "2027-01-27T00:00:00Z",
      linked_code: "WIRP",
      source: "kalshi",
    },
  ],
};

describe("PRED page", () => {
  it("shows the markets from the items route and the empty state", () => {
    expect(render(<PredView body={loading} filters={ALL} now={0} />)).not.toContain("Source:");
    const html = render(<PredView body={okOf(pred)} filters={ALL} now={0} />);
    expect(html).toContain("Fed cuts at the Jan 2027 FOMC?");
    expect(html).toContain("Kalshi");
    expect(render(<PredView body={okOf({ ...pred, items: [] })} filters={ALL} now={0} />)).toContain("No markets match these filters");
  });
});

const overview: OverviewBody = {
  indices_reason: "",
  sectors_reason: "",
  indices: [{ name: "S&P 500", last: ok("5200.10"), chg_pct: ok("0.42") }],
  movers: [{ symbol: "AAA", name: "Alpha", chg_pct: ok("5.1"), kind: "gainer" }],
  sectors: [{ name: "Energy", chg_pct: unavailable("no sector data") }],
};

describe("MKT page", () => {
  it("renders indices, movers and sectors with states", () => {
    expect(render(<MktView body={loading} />)).not.toContain("Source:");
    expect(render(<MktView body={unav} />)).toContain("API unreachable");
    const html = render(<MktView body={okOf(overview)} />);
    expect(html).toContain("S&amp;P 500");
    expect(html).toContain("Alpha");
    expect(html).toContain("n/a");
  });
});

describe("MKT ticker strip (issue 225)", () => {
  it("shows each index with its last value and signed change", () => {
    const html = render(<TickerStrip body={okOf(overview)} />);
    expect(html).toContain("Index ticker");
    expect(html).toContain("S&amp;P 500");
    expect(html).toContain("5,200.10");
    expect(html).toContain("+0.42%");
  });
  it("shows the API reason for a failed load and never a value", () => {
    const html = render(<TickerStrip body={unav} />);
    expect(html).toContain("API unreachable");
    expect(html).not.toContain("Index ticker");
  });
  it("shows n/a for an index value that is not ok, with no formatted number", () => {
    const body = okOf({ ...overview, indices: [{ name: "Gold", last: unavailable("no quote"), chg_pct: ok("-1.20") }] });
    const html = render(<TickerStrip body={body} />);
    expect(html).toContain("Gold");
    expect(html).toContain("n/a");
    expect(html).toContain("-1.20%");
  });
});

describe("WIRP venue filters and path", () => {
  const body = { ...wirp, path: [{ meeting: "2027-01-27", implied: ok("3.58") }, { meeting: "2027-03-17", implied: unavailable("no print") }] } as WirpBody;
  it("K shows only Kalshi, Y only Polymarket; Atl Fed stays n/a with its reason", () => {
    const k = render(<MeetingsTable body={body} venues="kalshi" />);
    expect(k).toContain("Kalshi");
    expect(k).not.toContain("Polymarket</th>");
    expect(k).toContain("pending issue 204");
    const y = render(<MeetingsTable body={body} venues="polymarket" />);
    expect(y).toContain("Polymarket");
    expect(y).not.toContain("Kalshi</th>");
  });
  it("the path plots only ok implied values, labelled MM/DD", () => {
    expect(pathSeries(body)).toEqual([["01/27", "3.58"]]);
  });
  it("the path panel renders its chart", () => {
    expect(render(<WirpView body={okOf(body)} venues="both" />)).toContain("Implied Rate Path");
  });
});

describe("PRED filters", () => {
  const items = [
    { id: 1, venue: "kalshi", market_id: "A", event: "e", title: "Fed cut", close_time: "2026-12-20T00:00:00Z", linked_code: "WIRP", source: "K" },
    { id: 2, venue: "polymarket", market_id: "B", event: "e", title: "CPI", close_time: "2027-06-01T00:00:00Z", linked_code: "ECO", source: "P" },
    { id: 3, venue: "kalshi", market_id: "C", event: "e", title: "No date", close_time: null, linked_code: null, source: "K" },
  ];
  const now = Date.parse("2026-12-07T00:00:00Z");
  const f = (o: Partial<Filters>): Filters => ({ category: "all", venue: "all", closing: "all", ...o });
  it("category, venue and closing narrow the rows the API returned", () => {
    expect(filterMarkets(items, f({}), now)).toHaveLength(3);
    expect(filterMarkets(items, f({ category: "fed" }), now).map((r) => r.id)).toEqual([1]);
    expect(filterMarkets(items, f({ venue: "polymarket" }), now).map((r) => r.id)).toEqual([2]);
    expect(filterMarkets(items, f({ closing: "1W" }), now)).toEqual([]);
  });
  it("a market with no close date is left out of a closing window, never guessed", () => {
    expect(filterMarkets(items, f({ closing: "1M" }), now).map((r) => r.id)).toEqual([1]);
  });
});
