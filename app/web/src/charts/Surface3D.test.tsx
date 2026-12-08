// Pure-builder tests for the 3D surface. Fixtures are labelled SAMPLE DATA and never reach a page.
import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import type { Val } from "../api/val";
import { Surface3D, surfaceOption, surfacePoints, surfaceTable } from "./Surface3D";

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
  it("renders a labelled image and a hidden data table on the server", () => {
    const h = renderToStaticMarkup(<Surface3D {...P} />);
    expect(h).toContain('role="img"');
    expect(h).toContain("SAMPLE surface");
    expect(h).toContain("<table");
  });
});
