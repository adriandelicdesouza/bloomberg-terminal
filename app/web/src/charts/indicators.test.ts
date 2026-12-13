import { describe, expect, it } from "vitest";

import { bollinger, ema, macd, rebase, rsi, sma } from "./indicators";

describe("indicators", () => {
  it("sma has warm-up blanks then the mean", () => {
    expect(sma([1, 2, 3, 4], 2)).toEqual(["", "1.5000", "2.5000", "3.5000"]);
  });
  it("ema seeds with the sma", () => {
    expect(ema([1, 2, 3], 2)).toEqual(["", "1.5000", "2.5000"]);
  });
  it("bollinger is symmetric around the mean", () => {
    const b = bollinger([1, 3], 2, 2);
    expect(b.mid[1]).toBe("2.0000");
    expect(b.upper[1]).toBe("4.0000");
    expect(b.lower[1]).toBe("0.0000");
  });
  it("rsi is 100 on a rising series and blank in warm-up", () => {
    const r = rsi([1, 2, 3, 4, 5], 3);
    expect(r.slice(0, 3)).toEqual(["", "", ""]);
    expect(r[3]).toBe("100.0000");
  });
  it("macd aligns with input", () => {
    const c = Array.from({ length: 40 }, (_, i) => i + 1);
    const m = macd(c);
    expect(m.macd).toHaveLength(40);
    expect(m.macd[24]).toBe("");
    expect(m.signal[39]).not.toBe("");
  });
  it("rebase starts both at 100 on the first shared date", () => {
    const r = rebase(
      [["d1", "10"], ["d2", "20"]],
      [["d2", "5"], ["d3", "10"]],
    );
    expect(r.a).toEqual([["d2", "100.0000"]]);
    expect(r.b).toEqual([["d2", "100.0000"], ["d3", "200.0000"]]);
  });
});
