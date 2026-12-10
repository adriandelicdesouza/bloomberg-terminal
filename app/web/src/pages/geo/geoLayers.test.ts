import { describe, expect, it } from "vitest";

import { toLayerRows } from "./GeoPage";

describe("toLayerRows", () => {
  it("maps GIS layer records to rows with an empty legend and hidden by default", () => {
    const rows = toLayerRows([{ id: "ind-population", label: "Total population", category: "Demographics" }]);
    expect(rows).toEqual([{ id: "ind-population", label: "Total population", legend: [], default_visible: false }]);
  });

  it("returns no rows when the service sends none", () => {
    expect(toLayerRows(undefined)).toEqual([]);
    expect(toLayerRows([])).toEqual([]);
  });
});
