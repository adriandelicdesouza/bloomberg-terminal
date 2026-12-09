// Static render tests for SURF 3.3 to 3.5. Fixtures are labelled SAMPLE DATA and never reach a page.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { ExpectedMoveResponse, SkewResponse, SmileResponse, TermResponse } from "../shared/types";
import { ExpectedMovePanel, SkewHistoryPanel, SkewNowPanel, SmilePanel, SmileTablePanel, TermLargePanel, skewSeries, smileRows, smileSeries, termCurves } from "./smile";

const html = (el: React.ReactElement) => renderToStaticMarkup(<QueryClientProvider client={new QueryClient()}>{el}</QueryClientProvider>);
const ok = (value: string) => ({ status: "ok" as const, value, source: "SAMPLE DATA", as_of: "2026-12-05" });
const gone = (reason: string) => ({ status: "unavailable" as const, reason });
const dflt = { kind: "default" as const };

const SMILE: SmileResponse = {
  status: "ok",
  terms: [
    { label: "3M", points: [{ x_label: "25P", iv: ok("0.26") }, { x_label: "50", iv: ok("0.24") }, { x_label: "25C", iv: gone("no quote") }] },
    { label: "1M", reason: "no stored grid for tenor 1M", points: [] },
  ],
};
const TERM: TermResponse = {
  status: "ok",
  term: [{ tenor: "1M", years: "0.0833", iv: ok("0.22") }, { tenor: "3M", years: null, iv: ok("0.23") }, { tenor: "6M", years: "0.5", iv: gone("no data") }],
  smile: [],
  structure: ok("Contango"),
  ratio_3m_30d: ok("1.06"),
  spread_pts: ok("1.4"),
};
const SKEW: SkewResponse = {
  status: "ok",
  now: [{ tenor: "1M", rr25: ok("-0.021"), bf25: ok("0.008"), rr10: gone("needs 10C and 10P stored") }],
  series: { rr25: [["2026-12-04", "-0.02"], ["2026-12-05", "-0.021"]], bf25: [["2026-12-05", "0.008"]] },
};
const MOVES: ExpectedMoveResponse = { status: "ok", rows: [{ expiry: "2027-01-15", move_pct: ok("0.05"), move_abs: ok("11.5") }] };

describe("3.3 Smile", () => {
  it("plots only usable points and keeps the rest out of the series", () => {
    const s = smileSeries(SMILE);
    expect(s[0]?.points).toEqual([["25P", "0.26"], ["50", "0.24"]]);
    expect(s[1]?.points).toEqual([]);
  });
  it("table rows keep n/a for a missing quote and the per-term reason shows", () => {
    expect(smileRows(SMILE)).toHaveLength(3);
    const h = html(<SmileTablePanel state={dflt} data={SMILE} />);
    expect(h).toContain("3M IV %");
    expect(h).toContain("n/a");
    expect(html(<SmilePanel state={dflt} data={SMILE} expiryLabel="3M" />)).toContain("no stored grid for tenor 1M");
  });
  it("shows the API reason when the route is unavailable", () => {
    expect(html(<SmilePanel state={dflt} data={{ status: "unavailable", reason: "No chain snapshot stored yet", terms: [] }} expiryLabel="3M" />)).toContain("No chain snapshot stored yet");
  });
});

describe("3.4 Term", () => {
  it("omits points with no usable IV or no years", () => {
    expect(termCurves(TERM)[0]?.points).toEqual([["1M", "0.0833", "0.22"]]);
    expect(html(<TermLargePanel state={dflt} data={TERM} />)).toContain("Term Structure");
  });
  it("renders expected move rows and the loading state", () => {
    expect(html(<ExpectedMovePanel state={dflt} data={MOVES} />)).toContain("Move %");
    expect(html(<ExpectedMovePanel state={{ kind: "loading" }} data={undefined} />)).toContain("Expected Move");
  });
});

describe("3.5 Skew", () => {
  it("builds both series from the API pairs", () => {
    const s = skewSeries(SKEW);
    expect(s[0]?.points).toHaveLength(2);
    expect(s[1]?.points).toHaveLength(1);
  });
  it("skew now keeps n/a for a missing 10D RR", () => {
    const h = html(<SkewNowPanel state={dflt} data={SKEW} />);
    expect(h).toContain("25D RR");
    expect(h).toContain("n/a");
    expect(html(<SkewHistoryPanel state={dflt} data={SKEW} />)).toContain("Skew History");
  });
  it("empty history shows its own state", () => {
    expect(html(<SkewHistoryPanel state={dflt} data={{ status: "ok", now: [], series: { rr25: [], bf25: [] } }} />)).toContain("No skew history stored yet");
  });
});
