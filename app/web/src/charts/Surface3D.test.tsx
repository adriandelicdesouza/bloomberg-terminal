// Pure-builder tests for the 3D surface. Fixtures are labelled SAMPLE DATA and never reach a page.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Val } from "../api/val";
import { atmPoints, extrapolatedPoints, labelValues, quotePoints, Surface3D, surfaceOption, surfacePoints, surfaceTable, xPosition } from "./Surface3D";

const ok = (value: string): Val => ({ status: "ok", value, source: "SAMPLE DATA", as_of: "2026-12-05" });
const gone: Val = { status: "unavailable", reason: "no quote" };
const P = {
  ariaLabel: "SAMPLE surface",
  cols: ["90%", "100%"],
  rows: ["1M", "3M"],
  cells: [[ok("0.26"), ok("0.24")], [gone, ok("0.23")]],
  legend: { min: "0.2", max: "0.3" },
  format: (s: string) => `${(Number(s) * 100).toFixed(1)}%`,
  axisTitles: { x: "Moneyness", y: "Tenor", z: "IV %" },
};

describe("Surface3D", () => {
  it("plots only ok or stale cells, as [x, y, z]", () => {
    expect(surfacePoints(P.cols, P.cells)).toEqual([[0, 0, 0.26], [1, 0, 0.24], [1, 1, 0.23]]);
  });
  it("the data table keeps n/a for a missing cell", () => {
    expect(surfaceTable(P).rows[1]).toEqual(["3M", "n/a", "23.0%"]);
  });
  it("uses the API legend bounds and the spec camera defaults", () => {
    const o = surfaceOption(P);
    expect(o.visualMap).toMatchObject({ min: 0.2, max: 0.3 });
    expect(o.grid3D.viewControl).toMatchObject({ projection: "perspective", alpha: 25, beta: 40, distance: 200 });
    expect(o.series[0]?.type).toBe("surface");
  });
  it("places the ATM line on the 100% column and drops rows without ATM", () => {
    expect(atmPoints(P.cols, ["0.24", null])).toEqual([[1, 0, 0.24]]);
    expect(atmPoints(["10P", "50", "10C"], ["0.2"])).toEqual([[1, 0, 0.2]]);
  });
  it("positions quote dots between columns and skips ones outside", () => {
    expect(xPosition(P.cols, "95.00")).toBeCloseTo(0.5);
    expect(quotePoints(P.cols, [{ row: 1, x: "95.00", iv: "0.25" }, { row: 0, x: "70.00", iv: "0.3" }])).toEqual([[0.5, 1, 0.25]]);
  });
  it("shades extrapolated cells with their quoted neighbour and adds the overlay series", () => {
    const flags = [[true, false], [true, false]];
    expect(extrapolatedPoints(P.cols, P.cells, flags)).toEqual([[0, 0, 0.26], [1, 0, 0.24], [1, 1, 0.23]]);
    const o = surfaceOption({ ...P, atm: ["0.24", "0.23"], quotes: [{ row: 0, x: "95", iv: "0.25" }], extrapolated: flags });
    expect(o.series.map((s: { type: string }) => s.type)).toEqual(["surface", "surface", "line3D", "scatter3D"]);
  });
  it("labels all three axes and uses canvas-safe colours (no CSS variables) for the WebGL text", () => {
    const o = surfaceOption(P);
    expect([o.xAxis3D.name, o.yAxis3D.name, o.zAxis3D.name]).toEqual(["Moneyness", "Tenor", "IV %"]);
    for (const a of [o.xAxis3D, o.yAxis3D, o.zAxis3D]) expect(a.axisLabel.show).toBe(true);
    expect(JSON.stringify(o)).not.toContain("var(--");
    expect(o.zAxis3D.axisLabel.formatter(0.26)).toBe("26.0%");
  });
  it("uses true numeric positions when labels are numbers, and positions otherwise", () => {
    const num = surfaceOption({ ...P, rows: ["11D", "30D"], quotes: [{ row: 1, x: "97", iv: "0.25" }] });
    expect(num.xAxis3D).toMatchObject({ type: "value", min: 90, max: 100 });
    expect(num.yAxis3D).toMatchObject({ type: "value", min: 11, max: 30 });
    expect(num.series[0]?.data[0]).toEqual([90, 11, 0.26]);
    expect(num.series[1]?.data).toEqual([[97, 30, expect.any(Number)]]);
    const byPosition = surfaceOption({ ...P, cols: ["10P", "50"], rows: ["1M", "3M"] });
    expect(byPosition.xAxis3D.type).toBe("category");
    expect(labelValues(["90%", "100%"])).toEqual([90, 100]);
    expect(labelValues(["10P", "50"])).toBeNull();
    expect(labelValues(["100%", "90%"])).toBeNull();
  });
  it("draws nothing extra when the API sends no extras", () => {
    expect(surfaceOption(P).series).toHaveLength(1);
  });
  it("renders a labelled image and a hidden data table on the server", () => {
    const h = renderToStaticMarkup(<Surface3D {...P} />);
    expect(h).toContain('role="img"');
    expect(h).toContain("SAMPLE surface");
    expect(h).toContain("<table");
  });
});
