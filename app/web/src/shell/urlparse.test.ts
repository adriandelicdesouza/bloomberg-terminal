import { describe, expect, it } from "vitest";

import { registerAll } from "../codes/codes";
import { Registry } from "../codes/registry";
import { occSymbol } from "../codes/grammar";
import { parseUrl } from "./urlparse";

function reg(): Registry {
  const r = new Registry();
  registerAll(r);
  return r;
}

const OCC = "AAPL260116C00150000";

describe("occSymbol", () => {
  it("accepts a bare OCC symbol", () => {
    expect(occSymbol(OCC)).toBe(OCC);
  });
  it("accepts an OCC symbol with an exchange suffix from a lookup", () => {
    expect(occSymbol(`${OCC} OPRA`)).toBe(OCC);
    expect(occSymbol(`${OCC} US`)).toBe(OCC);
  });
  it("rejects tickers", () => {
    expect(occSymbol("AAPL")).toBeNull();
    expect(occSymbol("AAPL US")).toBeNull();
  });
});

describe("parseUrl for option symbols", () => {
  it("routes an OCC symbol path to the DES page", () => {
    const r = parseUrl(`/${OCC}/DES`, "", reg());
    expect(r.redirect).toBeFalsy();
    expect(r.route).toEqual({ kind: "security", sec: OCC, func: "DES", sub: undefined, query: "" });
  });
  it("still rejects unknown symbols", () => {
    expect(parseUrl("/NOTAREALTHING123456789/DES", "", reg()).route.kind).toBe("global");
  });
});

