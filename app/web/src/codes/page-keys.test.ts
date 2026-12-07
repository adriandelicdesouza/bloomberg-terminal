import { describe, expect, it } from "vitest";

import { registerAll } from "./codes";
import { Registry } from "./registry";
import { resolve, type ResolveCtx } from "./resolve";

function reg(): Registry {
  const r = new Registry();
  registerAll(r);
  return r;
}
const ctx = (code: string): ResolveCtx => ({ route: { kind: "global", code, query: "" } });

describe("multi-character page keys (issue 130 PRED, issue 131 ECO)", () => {
  it("PRED CATEGORY, VENUE and CLOSING set their filter query", () => {
    expect(resolve("CATEGORY FED", ctx("PRED"), reg())).toEqual({ kind: "nav", route: { kind: "global", code: "PRED", query: "category=FED" } });
    expect(resolve("VENUE KALSHI", ctx("PRED"), reg())).toEqual({ kind: "nav", route: { kind: "global", code: "PRED", query: "venue=KALSHI" } });
    expect(resolve("CLOSING 1W", ctx("PRED"), reg())).toEqual({ kind: "nav", route: { kind: "global", code: "PRED", query: "closing=1W" } });
  });
  it("a bare CATEGORY, VENUE or CLOSING shows its values and changes nothing", () => {
    expect(resolve("CATEGORY", ctx("PRED"), reg())).toEqual({ kind: "info", message: "CATEGORY ALL, FED, ECONOMICS, RATES or FX" });
  });
  it("a value outside the list is refused with the list", () => {
    expect(resolve("VENUE NOPE", ctx("PRED"), reg())).toEqual({ kind: "error", message: "VENUE ALL, KALSHI or POLYMARKET" });
  });
  it("PRED MORE adds one page per step, as ECO does", () => {
    expect(resolve("MORE", ctx("PRED"), reg())).toEqual({ kind: "nav", route: { kind: "global", code: "PRED", query: "more=x" } });
  });
  it("ECO RANGE sets the range", () => {
    expect(resolve("RANGE 5Y", ctx("ECO"), reg())).toEqual({ kind: "nav", route: { kind: "global", code: "ECO", query: "range=5Y" } });
  });
});
