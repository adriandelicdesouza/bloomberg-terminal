// Static render tests for the M3 pages (ECO, VOLS, GEO, JOBS). Every state is rendered against
// labelled SAMPLE DATA from fixtures/m3.ts. Loading is the state before the first answer.
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";

import { fetchLoaded, loadedState, signed, text } from "./shared/apiData";
import { IndicatorPanel, indicatorColumns } from "./eco/EcoPage";
import { filterRows, SORT_WORDS, VolsView } from "./vols/VolsPage";
import { LayerPanel, GeoPage } from "./geo/GeoPage";
import { RunHistory, RunPopover, ScheduledJobs, isWorkerRunning, workerSubtitle, resultColour } from "./jobs/JobsPage";
import { ecoRows, jobRows, richCheapRows, SAMPLE_LABEL } from "../fixtures/m3";
import { pct } from "../format";

const html = (el: React.ReactElement) => renderToStaticMarkup(el);
const withQuery = (el: React.ReactElement) => html(<QueryClientProvider client={new QueryClient()}>{el}</QueryClientProvider>);

afterEach(() => vi.restoreAllMocks());

describe("shared page data", () => {
  it("maps an absent route to an explicit reason, never a value", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 404 })));
    const r = await fetchLoaded("/api/econ/dashboards");
    expect(r).toEqual({ kind: "unavailable", reason: "API route not built yet (HTTP 404)", status: 404 });
    vi.unstubAllGlobals();
  });

  it("uses the reason in a 503 body when there is one", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => new Response(JSON.stringify({ status: "unavailable", reason: "tiles timeout" }), { status: 503 })));
    expect(await fetchLoaded("/api/geo/style")).toMatchObject({ kind: "unavailable", reason: "tiles timeout", status: 503 });
    vi.unstubAllGlobals();
  });

  it("reports an unreachable API", async () => {
    vi.stubGlobal("fetch", vi.fn(async () => { throw new TypeError("offline"); }));
    expect(await fetchLoaded("/api/jobs")).toMatchObject({ kind: "unavailable", reason: "API unreachable", status: null });
    vi.unstubAllGlobals();
  });

  it("loading before the first answer, then the state of the answer", () => {
    expect(loadedState({})).toEqual({ kind: "loading" });
    expect(loadedState({ data: { kind: "ok", data: 1 } })).toEqual({ kind: "default" });
    expect(loadedState({ data: { kind: "unavailable", reason: "x", status: 404 } })).toEqual({ kind: "unavailable", reason: "x" });
  });

  it("signed prefixes a positive text value and leaves negatives and zero alone", () => {
    expect(signed(pct)("0.1")).toBe(`+${pct("0.1")}`);
    expect(signed(pct)("-0.4")).toBe(pct("-0.4"));
    expect(signed(pct)("0")).toBe(pct("0"));
  });

  it("text() builds an ok value with its source", () => {
    expect(text("SHOP", "API")).toMatchObject({ status: "ok", value: "SHOP", source: "API" });
  });
});

describe("ECO indicators", () => {
  it("default: rows numbered from 11 with titles, unavailable cell shows n/a and reason", () => {
    const out = html(<IndicatorPanel group="Inflation" rows={ecoRows} state={{ kind: "default" }} />);
    expect(out).toContain("Inflation Indicators");
    expect(out).toContain("CPI all items");
    expect(out).toContain("Core PCE price index");
    expect(out).toContain("n/a");
    expect(out).toContain("source down");
  });

  it("unavailable panel shows the API reason and no rows", () => {
    const out = html(<IndicatorPanel group="Inflation" rows={[]} state={{ kind: "unavailable", reason: "API route not built yet (HTTP 404)" }} />);
    expect(out).toContain("API route not built yet (HTTP 404)");
    expect(out).not.toContain("CPI all items");
  });

  it("loading renders no values before the delay", () => {
    expect(html(<IndicatorPanel group="Labour" rows={[]} state={{ kind: "loading" }} />)).not.toContain("CPI");
  });
});

describe("ECO table columns", () => {
  it("Trend is a column, Chg sorts on the raw value, and MORE appears past the shown rows", () => {
    const cols = indicatorColumns();
    expect(cols.find((c) => c.key === "trend")?.render).toBeTypeOf("function");
    expect(cols.find((c) => c.key === "chg")?.sortable).toBe(true);
    const out = html(<IndicatorPanel group="Inflation" rows={ecoRows} state={{ kind: "default" }} shown={1} />);
    expect(out).toContain("Trend");
    expect(out).toContain("type MORE");
  });
});

describe("VOLS screener", () => {
  it("filters rich and cheap by the API word and leaves warming rows out of neither set wrongly", () => {
    expect(filterRows(richCheapRows, "all")).toHaveLength(2);
    expect(filterRows(richCheapRows, "rich").map((r) => r.symbol)).toEqual(["SHOP"]);
    expect(filterRows(richCheapRows, "cheap").map((r) => r.symbol)).toEqual(["NEW"]);
  });

  it("renders the table with warming IVR and the subtitle", () => {
    const out = html(<VolsView rows={richCheapRows} asOf="2026-12-05" filter="all" universe="all" />);
    expect(out).toContain("Volatility Rich / Cheap");
    expect(out).toContain("SHOP");
    expect(out).toContain("warming up");
    expect(out).toContain("SURF");
  });

  it("formats vol fractions as percents and spreads as points", () => {
    const out = html(<VolsView rows={richCheapRows} asOf="2026-12-05" filter="all" universe="all" />);
    expect(out).toContain("58.3%");
    expect(out).toContain("44.0%");
    expect(out).toContain("16.8%");
    expect(out).toContain("+3.2 pts");
    expect(out).toContain("-0.4 pts");
  });

  it("no snapshots yet shows the page message", () => {
    const out = html(<VolsView rows={[]} asOf="" filter="all" universe="all" />);
    expect(out).toContain("No surfaces stored yet · first snapshot after 16:45");
  });

  it("an empty filter names the filter", () => {
    const out = html(<VolsView rows={richCheapRows.slice(0, 1)} asOf="2026-12-05" filter="cheap" universe="all" />);
    expect(out).toContain("No cheap names in this universe");
  });
});

describe("VOLS sort and universe", () => {
  it("SORT words map to the column keys; an unknown word has none", () => {
    expect(SORT_WORDS.IVR).toBe("ivr");
    expect(SORT_WORDS.EXP).toBe("exp");
    expect(SORT_WORDS.NOPE).toBeUndefined();
  });
  it("the universe shows in the panel header", () => {
    expect(html(<VolsView rows={richCheapRows} asOf="2026-12-05" filter="all" universe="holdings" />)).toContain("Universe holdings");
  });
});

describe("JOBS", () => {
  it("scheduled jobs list rows 11 onwards and colours the result word", () => {
    const out = html(<ScheduledJobs jobs={jobRows} state={{ kind: "default" }} onSelect={() => undefined} />);
    expect(out).toContain("11)");
    expect(out).toContain("Prices and FX close");
    expect(out).toContain("DISABLED");
  });

  it("an empty job list still renders a message, not a blank table", () => {
    expect(html(<ScheduledJobs jobs={[]} state={{ kind: "default" }} onSelect={() => undefined} />)).toContain("No jobs configured");
  });

  it("worker-down state shows the reason in place of rows", () => {
    const out = html(<ScheduledJobs jobs={[]} state={{ kind: "unavailable", reason: "worker not running" }} onSelect={() => undefined} />);
    expect(out).toContain("worker not running");
  });

  it("worker down: Next shows the reason, and run history is a dialog popover", () => {
    const out = html(<ScheduledJobs jobs={jobRows} state={{ kind: "default" }} onSelect={() => undefined} workerRunning={false} />);
    expect(out).toContain("n/a (worker not running)");
    const pop = withQuery(<RunPopover name="prices_fx_close" onClose={() => undefined} />);
    expect(pop).toContain('role="dialog"');
    expect(pop).toContain("Close");
  });

  it("worker status: ok and running count as running; others do not", () => {
    expect(isWorkerRunning({ status: "ok" })).toBe(true);
    expect(isWorkerRunning({ status: "running" })).toBe(true);
    for (const status of ["stale", "failing", null]) expect(isWorkerRunning({ status })).toBe(false);
    expect(workerSubtitle({ status: "ok" }, 3)).toBe("WORKER · 3 JOBS · RUNNING");
    expect(workerSubtitle({ status: "stale", reason: "no heartbeat" }, 3)).toBe("WORKER NOT RUNNING (no heartbeat)");
    expect(workerSubtitle({ status: null }, 3)).toBe("WORKER NOT RUNNING");
  });

  it("result colours by word", () => {
    expect(resultColour("OK 1 new 10-Q")).toBe("text.up");
    expect(resultColour("FAILED: timeout")).toBe("text.down");
    expect(resultColour("DISABLED")).toBe("text.muted");
  });

  it("run history shows its loading state", () => {
    expect(withQuery(<RunHistory name="prices_fx_close" />)).not.toContain("Never run");
  });

  it("sample rows are labelled as sample data in the fixture file", () => {
    expect(SAMPLE_LABEL).toBe("SAMPLE DATA");
  });
});

describe("GEO", () => {
  it("layers: empty list shows a message, loaded list shows toggles numbered from 11", () => {
    expect(html(<LayerPanel layers={[]} state={{ kind: "default" }} />)).toContain("No layers");
    const out = html(
      <LayerPanel layers={[{ id: "ports", label: "Ports", legend: [], default_visible: true }]} state={{ kind: "default" }} />,
    );
    expect(out).toContain("11)");
    expect(out).toContain("Ports");
  });

  it("layers unavailable shows the reason", () => {
    expect(html(<LayerPanel layers={[]} state={{ kind: "unavailable", reason: "GIS unavailable" }} />)).toContain("GIS unavailable");
  });

  it("the page loads with no data in the first render", () => {
    const out = withQuery(<GeoPage />);
    expect(out).toContain("Map ▾");
    expect(out).toContain("Portfolio Locations");
    expect(out).toContain("not wired yet (issue 111, O5)");
    expect(out).toContain("Loading map");
  });
});
