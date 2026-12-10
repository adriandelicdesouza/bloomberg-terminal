// Static render tests for the round-3 gaps: PRED (MORE, row detail, WIRP link), ECO (vintages column,
// vintage overlay and picker, observations MORE) and GEO (map embed, feature panel, camera). Fixture rows are
// SAMPLE DATA. The query cache is seeded so the pages render their loaded state without a network.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { MapEmbed, parseCamera, supportsWebGL } from "../charts/MapEmbed";
import type { ShellApi } from "../shell/context";
import { ShellContext } from "../shell/context";
import type { RouteCtx } from "../codes/route";
import { okV } from "../fixtures/m3";
import { IndicatorPanel, indicatorColumns, SeriesView, type IndicatorRow, type ObservationsBody } from "./eco/EcoPage";
import { GeoPage, FeaturePanel, gisReason, LayerPanel, type LayerRow } from "./geo/GeoPage";
import { filterMarkets, MarketsTable, PredView, RowDetail, rowCommand, ROWS_PER_PAGE, type Filters, type PredBody, type PredItem } from "./pred/PredPage";
import { SAMPLE_LABEL } from "../fixtures/m3";

const html = (el: React.ReactElement) => renderToStaticMarkup(el);
const ALL: Filters = { category: "all", venue: "all", closing: "all" };
const NOW = Date.parse("2026-12-07T00:00:00Z");

const market = (i: number, linked: string | null = "WIRP"): PredItem => ({
  id: i,
  venue: "kalshi",
  market_id: `SAMPLE-${i}`,
  event: `${SAMPLE_LABEL} event ${i}`,
  title: `${SAMPLE_LABEL} market ${i}`,
  close_time: "2027-01-27T00:00:00Z",
  linked_code: linked,
  source: "SAMPLE source",
});

const shellStub = (route: RouteCtx): ShellApi => ({
  run: () => undefined,
  route,
  setRows: () => undefined,
  setExport: () => undefined,
  setQuery: () => undefined,
  setFields: () => undefined,
});

function withShell(route: RouteCtx, el: React.ReactElement, cache?: [unknown[], unknown][]) {
  const client = new QueryClient();
  for (const [key, data] of cache ?? []) client.setQueryData(key, data);
  return renderToStaticMarkup(
    <QueryClientProvider client={client}>
      <ShellContext.Provider value={shellStub(route)}>{el}</ShellContext.Provider>
    </QueryClientProvider>,
  );
}

describe("PRED gaps (issue 130)", () => {
  const items = Array.from({ length: ROWS_PER_PAGE + 7 }, (_, i) => market(i + 1));
  const body: PredBody = { status: "ok", items };

  it("MORE: the first page shows 83 rows and says how many are left", () => {
    const out = html(<PredView body={{ kind: "ok", value: body, source: "API", asOf: "" }} filters={ALL} now={NOW} shown={ROWS_PER_PAGE} />);
    expect(out).toContain(`Showing ${ROWS_PER_PAGE} of ${items.length} · type MORE`);
    expect(out).toContain('data-row="93"');
    expect(out).not.toContain('data-row="94"');
  });

  it("MORE: one more step shows every row", () => {
    const out = html(<PredView body={{ kind: "ok", value: body, source: "API", asOf: "" }} filters={ALL} now={NOW} shown={ROWS_PER_PAGE * 2} />);
    expect(out).not.toContain("type MORE");
    expect(out).toContain('data-row="90"');
  });

  it("a market title is a command button: clicking dispatches its row number, as typing it does", () => {
    const out = html(<MarketsTable body={body} filters={ALL} now={NOW} />);
    expect(out).toContain('data-cmd="11"');
  });

  it("Linked To dispatches the linked code (WIRP click-through)", () => {
    const out = html(<MarketsTable body={{ status: "ok", items: [market(1, "WIRP")] }} filters={ALL} now={NOW} />);
    expect(out).toContain('data-cmd="WIRP"');
  });

  it("row detail popover shows the API fields and marks rules and venue link as not in the route", () => {
    const out = html(<RowDetail item={market(3)} onClose={() => undefined} />);
    expect(out).toContain('role="dialog"');
    expect(out).toContain("Resolution source");
    expect(out).toContain("SAMPLE source");
    expect(out).toContain("Rules");
    expect(out).toContain("not in /api/pred/markets");
    expect(out).toContain("Close detail");
  });

  it("PredView opens the detail for the chosen market only", () => {
    const loaded = { kind: "ok" as const, value: body, source: "API", asOf: "" };
    const open = html(<PredView body={loaded} filters={ALL} now={NOW} detail={market(2)} onCloseDetail={() => undefined} />);
    expect(open).toContain("Market detail");
    const closed = html(<PredView body={loaded} filters={ALL} now={NOW} detail={null} onCloseDetail={() => undefined} />);
    expect(closed).not.toContain("Market detail");
  });

  it("row commands carry the market id in the route query", () => {
    const route: RouteCtx = { kind: "global", code: "PRED", query: "more=x" };
    const cmd = rowCommand(route, 42);
    expect(cmd).toEqual({ kind: "nav", route: { kind: "global", code: "PRED", query: "more=x&row=42" } });
    expect(filterMarkets(items, ALL, NOW)).toHaveLength(items.length);
  });
});

describe("ECO gaps (issue 131)", () => {
  const rows: IndicatorRow[] = [
    { series_id: "CPIAUCSL", title: `${SAMPLE_LABEL} CPI`, format: "pct", last: okV("3.1"), prev: okV("3.0"), chg: okV("0.1"), period: "2026-10", released_at: "2026-11-13", frequency: "M", source: "FRED", spark: [] },
  ];

  it("the vintage column is off by default; when on it is unavailable with its reason", () => {
    const off = html(<IndicatorPanel group="Inflation" rows={rows} state={{ kind: "default" }} />);
    expect(off).not.toContain(">Vintage<");
    const on = html(<IndicatorPanel group="Inflation" rows={rows} state={{ kind: "default" }} vintages />);
    expect(on).toContain("Vintage");
    expect(on).toContain("not in /api/econ/dashboards rows");
    expect(indicatorColumns(false).map((c) => c.key)).not.toContain("vintage");
    expect(indicatorColumns(true).map((c) => c.key)).toContain("vintage");
  });

  const SERIES = "CPIAUCSL";
  const info = { series_id: SERIES, title: "CPI", units: "Index", frequency: "M", seasonal_adjustment: null, source: "FRED", last_updated: null, notes: null, format: "pct" };
  const seriesCache = (points: [string, ReturnType<typeof okV>][]): [unknown[], unknown][] => [
    [["eco", "series", SERIES], { kind: "ok", data: info }],
    [["eco", "obs", SERIES, "5Y", "level"], { kind: "ok", data: { points } as ObservationsBody }],
    [["eco", "vint", SERIES], { kind: "ok", data: { status: "ok", series_id: SERIES, vintages: ["2026-03-14", "2026-04-10"] } }],
  ];
  const pts = (n: number): [string, ReturnType<typeof okV>][] =>
    Array.from({ length: n }, (_, i) => [`2026-${String((i % 12) + 1).padStart(2, "0")}-01`, okV(String(i))]);

  it("observations: 73 rows per step with MORE, the newest first", () => {
    const route: RouteCtx = { kind: "global", code: "ECO", arg: SERIES, query: "" };
    const first = withShell(route, <SeriesView id={SERIES} range="5Y" transform="level" params={new URLSearchParams()} />, seriesCache(pts(80)));
    expect(first).toContain("Showing 73 of 80 · type MORE");
    expect(first).toContain("21)");
    const more = withShell(route, <SeriesView id={SERIES} range="5Y" transform="level" params={new URLSearchParams("more=x")} />, seriesCache(pts(80)));
    expect(more).not.toContain("type MORE");
  });

  it("vintage overlay: the picked vintage is named in the legend and its choice is marked pressed", () => {
    const route: RouteCtx = { kind: "global", code: "ECO", arg: SERIES, query: "vintage=2026-03-14" };
    const cache: [unknown[], unknown][] = [
      ...seriesCache(pts(3)),
      [["eco", "obs", SERIES, "5Y", "level", "vintage", "2026-03-14"], { kind: "ok", data: { points: pts(3) } }],
    ];
    const out = withShell(route, <SeriesView id={SERIES} range="5Y" transform="level" params={new URLSearchParams("vintage=2026-03-14")} />, cache);
    expect(out).toContain("■ latest ┅ vintage 2026-03-14");
    expect(out).toContain('aria-pressed="true"');
    expect(out).toContain("No overlay");
  });

  it("no vintages route (404) says so in the picker panel", () => {
    const route: RouteCtx = { kind: "global", code: "ECO", arg: SERIES, query: "" };
    const cache: [unknown[], unknown][] = [
      ...seriesCache(pts(2)).filter(([k]) => (k as string[])[1] !== "vint"),
      [["eco", "vint", SERIES], { kind: "unavailable", reason: "not ALFRED", status: 404 }],
    ];
    const out = withShell(route, <SeriesView id={SERIES} range="5Y" transform="level" params={new URLSearchParams()} />, cache);
    expect(out).toContain("No vintages for this source");
  });
});

describe("GEO gaps (issue 133)", () => {
  const layers: LayerRow[] = [{ id: "ports", label: "Ports", legend: [], default_visible: true }];

  it("the map needs WebGL in this environment and loads nothing in its place", () => {
    expect(supportsWebGL()).toBe(false);
    expect(html(<MapEmbed style={{ version: 8 }} />)).toContain("Map needs WebGL");
  });

  it("camera from the URL: valid coordinates and zoom, invalid ones are ignored", () => {
    expect(parseCamera("at=51.5,-0.12&z=10")).toEqual({ lat: 51.5, lon: -0.12, zoom: 10 });
    expect(parseCamera("at=95,0")).toBeUndefined();
    expect(parseCamera("z=4")).toBeUndefined();
  });

  it("GIS down: the banner and the map panel carry the reason, and no layers are shown", () => {
    const route: RouteCtx = { kind: "global", code: "GEO", query: "" };
    const cache: [unknown[], unknown][] = [[["geo", "style"], { kind: "unavailable", reason: "GIS unavailable: unreachable", status: 503 }]];
    const out = withShell(route, <GeoPage route={route} />, cache);
    expect(out).toContain("GIS unavailable: unreachable");
    expect(out).not.toContain("GIS unavailable: GIS unavailable");
    expect(out).not.toContain("Map needs WebGL");
  });

  it("GIS up: the map panel hands the style to the embed (which needs WebGL here)", () => {
    const route: RouteCtx = { kind: "global", code: "GEO", query: "at=51.5,-0.12&z=10" };
    const cache: [unknown[], unknown][] = [
      [["geo", "style"], { kind: "ok", data: { version: 8, sources: {}, layers: [] } }],
      [["geo", "layers"], { kind: "ok", data: { levels: [], layers: [{ id: "ports", label: "Ports", category: "Infrastructure" }] } }],
    ];
    const out = withShell(route, <GeoPage route={route} />, cache);
    expect(out).toContain("Map needs WebGL");
    expect(out).toContain("1 LAYERS");
  });

  it("feature panel: attributes as Field | Value, and an empty state before a selection", () => {
    const shown = html(<FeaturePanel state={{ kind: "default" }} attributes={[{ field: "name", value: "Los Angeles" }]} />);
    expect(shown).toContain("Field");
    expect(shown).toContain("Los Angeles");
    expect(html(<FeaturePanel state={{ kind: "default" }} attributes={null} />)).toContain("Select a feature on the map");
  });

  it("a layer shows hidden when the page says so (controlled visibility)", () => {
    const out = html(<LayerPanel layers={layers} state={{ kind: "default" }} on={{ ports: false }} onToggle={() => undefined} />);
    expect(out).toContain("☐ Ports");
    expect(out).toContain('id="geo-layers"');
  });

  it("a reason that already says GIS unavailable is not prefixed twice", () => {
    expect(gisReason("GIS unavailable: timeout")).toBe("GIS unavailable: timeout");
    expect(gisReason("timeout")).toBe("GIS unavailable: timeout");
  });
});
