import { describe, expect, it } from "vitest";

import { ok, unavailable } from "../fixtures/sample";
import { bucketBarLayout, pieLayout, wedgePath } from "./pie";

describe("allocation pie geometry", () => {
  it("splits the circle by the API percentages and names the skipped groups", () => {
    const layout = pieLayout([
      { bucket: "EQUITY", current_pct: ok("75.0"), mv_usd: ok("7500") },
      { bucket: "ETF", current_pct: ok("25.0") },
      { bucket: "CASH", current_pct: unavailable("no mark") },
    ]);
    expect(layout.skipped).toEqual(["CASH"]);
    expect(layout.slices.map((s) => s.bucket)).toEqual(["EQUITY", "ETF"]);
    expect(layout.slices[0]?.start).toBeCloseTo(0);
    expect(layout.slices[0]?.end).toBeCloseTo(1.5 * Math.PI);
    expect(layout.slices[1]?.end).toBeCloseTo(2 * Math.PI);
    expect(layout.slices[0]?.value).toBe("7500");
    expect(layout.slices[1]?.value).toBeNull();
  });

  it("draws a single full group as a circle", () => {
    expect(wedgePath(50, 50, 40, 0, 2 * Math.PI)).toContain("A 40 40 0 1 1");
  });
});

describe("bucketBarLayout", () => {
  it("sizes each holding as its share of the bucket and skips holdings without a value", () => {
    const members = [
      { display_name: "AAA", pct: ok("30.0") },
      { display_name: "BBB", pct: ok("10.0") },
      { display_name: "CCC", pct: unavailable("no mark") },
    ];
    const layout = bucketBarLayout(members, ok("40.0"));
    expect(layout.segments.map((s) => s.name)).toEqual(["AAA", "BBB"]);
    expect(layout.segments[0]?.width).toBe("75.00%");
    expect(layout.segments[1]?.width).toBe("25.00%");
    expect(layout.skipped).toEqual(["CCC"]);
  });

  it("gives no width when the bucket has no ok percentage", () => {
    const layout = bucketBarLayout([{ display_name: "AAA", pct: ok("30.0") }], unavailable("no mark"));
    expect(layout.segments[0]?.width).toBe("0.00%");
  });
});
