import { describe, expect, it } from "vitest";

import { compareDecimal } from "./decimal";

// Ordering of decimal strings without Number: negatives, zero, differing scales and leading zeros.
describe("compareDecimal", () => {
  it.each([
    ["1", "2", -1],
    ["2", "1", 1],
    ["1.5", "1.5", 0],
    ["1.50", "1.5", 0],
    ["10", "9", 1],
    ["9.99", "10", -1],
    ["0.1", "0.09", 1],
    ["-1", "1", -1],
    ["-2", "-1", -1],
    ["-1", "-2", 1],
    ["-0.5", "-0.25", -1],
    ["0", "-0", 0],
    ["-0.0", "0", 0],
    ["-0.001", "0", -1],
    ["0", "0.001", -1],
    ["123456789012345678901234567890", "123456789012345678901234567891", -1],
    ["0.10000000000000000001", "0.1", 1],
  ])("compareDecimal(%s, %s) = %i", (a, b, expected) => {
    expect(compareDecimal(a, b)).toBe(expected);
  });
  it("sorts a mixed list correctly", () => {
    const xs = ["3.10", "-0.4", "0", "12", "-12.5", "0.05", "-0.45"];
    const sorted = [...xs].sort(compareDecimal);
    expect(sorted).toEqual(["-12.5", "-0.45", "-0.4", "0", "0.05", "3.10", "12"]);
  });
});
