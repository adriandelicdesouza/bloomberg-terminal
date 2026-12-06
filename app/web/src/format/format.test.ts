import { describe, expect, it } from "vitest";

import * as f from "./index";
import { parseDec, roundDec } from "./decimal";

type Row = [string, string];

function table(name: string, fn: (s: string) => string, rows: Row[]) {
  describe(name, () => {
    it.each(rows)("%s -> %s", (input, out) => expect(fn(input)).toBe(out));
  });
}

describe("roundDec half-even", () => {
  it.each([
    ["0.125", 2, "0.12"],
    ["0.135", 2, "0.14"],
    ["0.1251", 2, "0.13"],
    ["2.5", 0, "2"],
    ["3.5", 0, "4"],
    ["-2.5", 0, "-2"],
    ["9.995", 2, "10.00"],
    ["-0.004", 2, "0.00"],
    ["999999999999.5", 0, "1000000000000"],
  ] as [string, number, string][])("%s @%i -> %s", (s, dp, out) => {
    const r = roundDec(parseDec(s), dp);
    expect(`${r.neg ? "-" : ""}${r.int}${r.frac ? "." + r.frac : ""}`).toBe(out);
  });
  it("rejects non-decimal strings", () => {
    expect(() => parseDec("1e5")).toThrow();
    expect(() => parseDec("abc")).toThrow();
  });
});

table("price", f.price, [
  ["231.4", "231.40"],
  ["-231.405", "-231.40"],
  ["231.415", "231.42"],
  ["0", "0.00"],
  ["0.81225", "0.8122"],
  ["-0.5", "-0.5000"],
  ["1234567.891", "1,234,567.89"],
  ["0.00001", "0.00"],
]);

describe("fxRate", () => {
  it.each([
    ["1.08125", "", "1.0812"],
    ["1.08135", "EURUSD", "1.0814"],
    ["151.235", "USDJPY", "151.24"],
    ["-0.00005", "", "0.0000"],
  ])("%s %s -> %s", (s, pair, out) => expect(f.fxRate(s, pair)).toBe(out));
});

table("money", (s) => f.money(s), [
  ["27768.4", "27,768"],
  ["-27768.5", "-27,768"],
  ["27769.5", "27,770"],
  ["0", "0"],
  ["12345678901234", "12,345,678,901,234"],
]);
table("money 2dp", (s) => f.money(s, 2), [["1234.565", "1,234.56"], ["-0.005", "0.00"]]);

table("moneyAbbr", f.moneyAbbr, [
  ["11153000000", "11.153B"],
  ["-11153500000", "-11.154B"],
  ["11152500000", "11.152B"],
  ["999999600", "1.000B"],
  ["1500", "1.500K"],
  ["999", "999"],
  ["0", "0"],
  ["2500000000000", "2.500T"],
]);

table("qty", f.qty, [
  ["10000", "10,000"],
  ["-10000", "-10,000"],
  ["12.50", "12.5"],
  ["0.123456", "0.1235"],
  ["0.12345", "0.1234"],
  ["0", "0"],
]);

describe("pct", () => {
  it.each([
    ["23.65", "iv", "23.6%"],
    ["23.75", "iv", "23.8%"],
    ["4.175", "yield", "4.18%"],
    ["-1.05", "weight", "-1.0%"],
    ["0", "weight", "0.0%"],
    ["1234.5", "weight", "1,234.5%"],
  ] as [string, f.PctKind, string][])("%s %s -> %s", (s, k, out) => expect(f.pct(s, k)).toBe(out));
});

table("pctChg", f.pctChg, [
  ["0.425", "+0.42%"],
  ["-1.4", "-1.40%"],
  ["0", "0.00%"],
  ["-0.001", "0.00%"],
  ["1234.565", "+1,234.56%"],
]);

table("bp", (s) => f.bp(s), [["12.5", "+12"], ["-13.5", "-14"], ["0", "0"], ["1500", "+1,500"]]);
it("bp suffix", () => expect(f.bp("12", true)).toBe("+12 bp"));

table("ratePct", f.ratePct, [["4.315", "4.32%"], ["4.305", "4.30%"], ["-0.1", "-0.10%"], ["0", "0.00%"]]);
it("rateRange", () => expect(f.rateRange("3.5", "3.75")).toBe("3.50-3.75"));

table("prob", f.prob, [["16.5", "16%"], ["17.5", "18%"], ["0", "0%"], ["100", "100%"]]);
table("pts", f.pts, [["1.45", "+1.4 pts"], ["-1.35", "-1.4 pts"], ["0", "0.0 pts"]]);

describe("greek", () => {
  it.each([
    ["0.525", 2, true, "+0.52"],
    ["-0.535", 2, true, "-0.54"],
    ["0.12345", 4, false, "0.1234"],
    ["0", 2, true, "0.00"],
  ] as [string, number, boolean, string][])("%s -> %s", (s, dp, signed, out) =>
    expect(f.greek(s, dp, signed)).toBe(out),
  );
});

table("ratio", (s) => f.ratio(s), [["1.075", "1.08"], ["-2.345", "-2.34"], ["0", "0.00"], ["1234.5", "1,234.50"]]);
it("ratio multiple", () => expect(f.ratio("28.4", true)).toBe("28.40x"));

table("count", f.count, [["48211904", "48,211,904"], ["-1000", "-1,000"], ["0", "0"], ["2.5", "2"]]);
table("millions", f.millions, [["-1234.4", "(1,234)"], ["1234.5", "1,234"], ["1235.5", "1,236"], ["0", "0"], ["-0.4", "0"]]);

describe("compareDecimal", () => {
  it.each([
    ["1.10", "1.1", 0],
    ["-2", "1", -1],
    ["10", "9.99", 1],
    ["-10", "-9.99", -1],
    ["0.001", "0", 1],
    ["-0", "0", 0],
  ] as [string, string, number][])("%s vs %s", (a, b, c) => expect(f.compareDecimal(a, b)).toBe(c));
  it("sorts", () => expect(["3", "-1.5", "10", "2.25"].sort(f.compareDecimal)).toEqual(["-1.5", "2.25", "3", "10"]));
});

describe("dates in America/Toronto", () => {
  it.each([
    // Before the March 2026 DST start (EST, UTC-5) and after it (EDT, UTC-4).
    ["2026-03-08T06:59:00Z", "2026-03-08 01:59 ET"],
    ["2026-03-08T07:00:00Z", "2026-03-08 03:00 ET"],
    // November 2026 DST end: 05:59Z is 01:59 EDT, 06:00Z is 01:00 EST.
    ["2026-11-01T05:59:00Z", "2026-11-01 01:59 ET"],
    ["2026-11-01T06:00:00Z", "2026-11-01 01:00 ET"],
    // Crossing midnight: 03:30Z is the previous Toronto day.
    ["2026-12-06T03:30:00Z", "2026-12-05 22:30 ET"],
  ])("%s -> %s", (iso, out) => expect(f.stamp(iso)).toBe(out));

  it("short forms and labels", () => {
    expect(f.date("2026-12-06T03:30:00Z")).toBe("2026-12-05");
    expect(f.shortDate("2026-12-05")).toBe("12/05/26");
    expect(f.date("2026-12-05")).toBe("2026-12-05"); // calendar date: not shifted
    expect(f.time("2026-07-01T19:42:00Z")).toBe("15:42");
    expect(f.closeLabel("2026-12-05")).toBe("12/05 close");
    expect(f.quoteTime("2026-07-01T19:42:00Z", "delayed")).toBe("15:42d");
    expect(f.quoteTime("2026-07-01T20:00:00Z", "eod")).toBe("16:00e");
  });
});
