// Static render of WL: table states, the add form and the command-line argument parser.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ok, SAMPLE, stale, unavailable, warming } from "../../fixtures/sample";
import { AddPanel, parseArg, toWatchRow, WatchlistPanel, type WatchRow } from "./WlPage";

const row = (over: Partial<WatchRow> = {}): WatchRow => ({
  id: "1",
  instrument_id: "i1",
  ticker: "NVDA",
  display_name: "NVIDIA Corp",
  tags: ["ai", "semis"],
  last: stale("142.10"),
  day_pct: ok("-1.2"),
  spark_1m: unavailable("no series"),
  fv_gap_pct: ok("-12.4"),
  iv30: ok("47.9"),
  iv_rank: warming(),
  verdict: ok("NEUTRAL"),
  added_at: "2026-11-02",
  ...over,
});

describe("WL table", () => {
  it("renders loading and unavailable as panel states", () => {
    expect(renderToStaticMarkup(<WatchlistPanel state={{ kind: "loading" }} />)).not.toContain("<table");
    expect(renderToStaticMarkup(<WatchlistPanel state={{ kind: "unavailable", reason: "HTTP 404" }} />)).toContain("HTTP 404");
  });

  it("renders rows with stale and warming cells and numbered rows", () => {
    const html = renderToStaticMarkup(<WatchlistPanel state={{ kind: "default" }} rows={[row()]} />);
    expect(html).toContain("11) ");
    expect(html).toContain("STALE");
    expect(html).toContain("warming up");
    expect(html).toContain("NEUTRAL");
    expect(html).toContain("n/a");
    expect(SAMPLE).toBe("SAMPLE DATA");
  });

  it("shows the empty line", () => {
    expect(renderToStaticMarkup(<WatchlistPanel state={{ kind: "default" }} rows={[]} />)).toContain("Watchlist is empty · type WL ADD &lt;TICKER&gt;");
  });
});

describe("WL security name", () => {
  it("a row with a name renders the name with the ticker beside it, not an Item label", () => {
    const html = renderToStaticMarkup(<WatchlistPanel state={{ kind: "default" }} rows={[row({ display_name: "NVIDIA Corp", ticker: "NVDA" })]} />);
    expect(html).toContain("NVIDIA Corp NVDA");
    expect(html).not.toContain("Item");
    expect(html).not.toContain("#");
  });

  it("a null name shows Name not stored, never an index or an id", () => {
    const watch = toWatchRow({ instrument_id: 42, display_symbol: "NVDA", name: null, note: null, tags: [], added_at: "2026-11-02", last: null, day_pct: null, as_of: null, source: null, closes: [] });
    const html = renderToStaticMarkup(<WatchlistPanel state={{ kind: "default" }} rows={[watch]} />);
    expect(html).toContain("Name not stored");
    expect(html).not.toContain("Item");
    expect(html).not.toContain("#42");
    expect(html).not.toContain("Instrument 42");
  });
});

describe("WL add panel", () => {
  it("shows the numbered fields and the add button", () => {
    const html = renderToStaticMarkup(
      <AddPanel ticker="" tags="" onTicker={() => undefined} onTags={() => undefined} onAdd={() => undefined} busy={false} message="" />,
    );
    expect(html).toContain("1) Security");
    expect(html).toContain("2) Tags");
    expect(html).toContain("3) Add");
  });
});

describe("WL command-line argument", () => {
  it("parses ADD and DEL with tags", () => {
    expect(parseArg("ADD MSFT ai semis")).toEqual({ op: "ADD", ticker: "MSFT", tags: ["ai", "semis"] });
    expect(parseArg("DEL MSFT")).toEqual({ op: "DEL", ticker: "MSFT", tags: [] });
    expect(parseArg(undefined)).toBeNull();
    expect(parseArg("FOO BAR")).toBeNull();
  });
});
