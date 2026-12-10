import { describe, expect, it } from "vitest";

import { absoluteStyle } from "./MapEmbed";

describe("absoluteStyle", () => {
  it("makes relative tile URLs absolute and keeps the placeholders", () => {
    const style = {
      version: 8,
      sources: { state: { type: "vector", tiles: ["/api/geo/tiles/state/{z}/{x}/{y}.mvt"] } },
      layers: [],
    };
    const out = absoluteStyle(style, "https://example.test") as typeof style;
    expect(out.sources.state.tiles).toEqual(["https://example.test/api/geo/tiles/state/{z}/{x}/{y}.mvt"]);
    expect(out.layers).toEqual([]);
  });

  it("leaves absolute URLs alone and returns non-style input unchanged", () => {
    const style = { version: 8, sources: { x: { type: "vector", tiles: ["https://cdn.test/{z}/{x}/{y}.pbf"] } }, layers: [] };
    expect((absoluteStyle(style, "https://example.test") as typeof style).sources.x.tiles).toEqual([
      "https://cdn.test/{z}/{x}/{y}.pbf",
    ]);
    expect(absoluteStyle(null, "https://example.test")).toBeNull();
  });
});
