import { describe, expect, it } from "vitest";

import { registerAll } from "../codes/codes";
import { Registry } from "../codes/registry";
import { resolve } from "../codes/resolve";
import { localSuggestions } from "./suggest";

const reg = () => {
  const r = new Registry();
  registerAll(r);
  return r;
};

describe("FX pairs and FILINGS", () => {
  it("EURUSD and EUR/USD open FX research, not a lookup", () => {
    for (const line of ["EURUSD", "eur/usd"]) {
      expect(resolve(line, { route: null }, reg())).toEqual({ kind: "nav", route: { kind: "global", code: "FX", arg: "EURUSD", query: "" } });
    }
  });
  it("a ticker that is not a currency pair still looks up", () => {
    expect(resolve("ABCDEF", { route: null }, reg())?.kind).toBe("lookup");
  });
  it("FILINGS on a security opens the filings page", () => {
    expect(resolve("FILINGS", { route: { kind: "security", sec: "AAPL", func: "VAL", query: "" } }, reg())).toMatchObject({ kind: "nav", route: { func: "FILINGS" } });
    expect(resolve("AAPL FILINGS", { route: null }, reg())).toMatchObject({ kind: "lookup", func: "FILINGS" });
  });
});

describe("local suggestions", () => {
  it("lists codes, FX pairs and asset classes by prefix", () => {
    const r = reg();
    expect(localSuggestions("FIL", r).map((s) => s.fill)).toContain("FILINGS");
    expect(localSuggestions("EURU", r).map((s) => s.fill)).toContain("EURUSD");
    expect(localSuggestions("FOR", r).some((s) => s.kind === "Asset class")).toBe(true);
    expect(localSuggestions("", r)).toEqual([]);
  });
});
