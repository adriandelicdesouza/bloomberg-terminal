import { describe, expect, it } from "vitest";

import { ivPct } from "./numbers";

describe("ivPct", () => {
  it("shows a fraction as a percent without floats", () => {
    expect(ivPct("0.236")).toBe("23.6%");
    expect(ivPct("0.2355", 2)).toBe("23.55%");
    expect(ivPct("1.25")).toBe("125.0%");
    expect(ivPct("0")).toBe("0.0%");
  });
  it("signs differences when asked and rounds half-even", () => {
    expect(ivPct("0.021", 1, true)).toBe("+2.1%");
    expect(ivPct("-0.021", 1, true)).toBe("-2.1%");
    expect(ivPct("0.00125", 1)).toBe("0.1%");
  });
});
