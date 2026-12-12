// #588: sector outlines must paint above the item tiles, or they are hidden by the tiles that fill each sector.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it, vi } from "vitest";

import { HeatPage } from "./HeatPage";

const constituents = {
  status: "ok",
  value: {
    index: "sp500",
    count: 3,
    constituents: [
      { symbol: "AAA", yahoo_symbol: "AAA", name: "Aaa Co", sector: "Tech" },
      { symbol: "BBB", yahoo_symbol: "BBB", name: "Bbb Co", sector: "Tech" },
      { symbol: "CCC", yahoo_symbol: "CCC", name: "Ccc Co", sector: "Energy" },
    ],
  },
};

const quotes = {
  status: "ok",
  source: "test",
  value: {
    rows: [
      { symbol: "AAA", status: "ok", chg_pct: "1.2", market_cap: "100" },
      { symbol: "BBB", status: "ok", chg_pct: "-0.5", market_cap: "50" },
      { symbol: "CCC", status: "ok", chg_pct: "0.3", market_cap: "70" },
    ],
  },
};

vi.mock("../shared/apiData", () => ({
  useLoaded: (_key: unknown[], url: string | null) => {
    if (url === null) return { data: undefined };
    const body = url.includes("constituents") ? constituents : quotes;
    return { data: { kind: "ok", data: body } };
  },
}));

describe("HeatPage sector outlines", () => {
  it("draws each sector outline above the item tiles (zIndex) so the border is visible", () => {
    const html = renderToStaticMarkup(<HeatPage embedded />);
    // Each sector label is rendered inside its outline div; the outline carries z-index:1.
    expect(html).toContain(">Tech<");
    expect(html).toContain(">Energy<");
    const outlines = html.match(/<div style="[^"]*z-index:1[^"]*"/g) ?? [];
    expect(outlines.length).toBe(2);
  });
});
