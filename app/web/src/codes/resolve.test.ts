import { describe, expect, it } from "vitest";

import { CODES, registerAll } from "./codes";
import { Registry } from "./registry";
import { afterLookup, lookingUp, resolve, type ResolveCtx } from "./resolve";
import type { Command, RouteCtx } from "./route";
import { label, path } from "./route";

function reg(): Registry {
  const r = new Registry();
  registerAll(r);
  return r;
}

const SURF_KEYS = ["C", "P", "M", "E", "0", "T"];
function regWithSurfKeys(): Registry {
  const r = new Registry();
  for (const e of CODES) {
    r.register(
      e.code === "SURF"
        ? { ...e, pageKeys: SURF_KEYS.map((k) => ({ key: k, label: k, run: () => ({ kind: "local", key: k }) as Command })) }
        : e,
    );
  }
  return r;
}

const sec = (s: string, func = "VAL", sub?: string): RouteCtx => ({ kind: "security", sec: s, func, sub, query: "" });
const glob = (code: string, arg?: string): RouteCtx => ({ kind: "global", code, arg, query: "" });
const onPort: ResolveCtx = { route: glob("PORT") };
const onSurf: ResolveCtx = { route: sec("AAPL", "SURF", "3.1") };

function show(c: Command | null): string {
  if (!c) return "null";
  switch (c.kind) {
    case "nav":
      return `nav ${path(c.route)}`;
    case "lookup":
      return `lookup ${c.ticker}${c.exch ? ` ${c.exch}` : ""} ${c.func}${c.sub ? ` ${c.sub}` : ""}`;
    case "error":
    case "info":
      return `${c.kind}: ${c.message}`;
    case "row":
      return `row ${c.n}`;
    case "field":
      return `field ${c.n}`;
    case "local":
      return `local ${c.key}`;
    default:
      return c.kind;
  }
}

describe("grammar productions and resolution order", () => {
  const r = regWithSurfKeys();
  const rows = { 11: { kind: "nav", route: sec("MSFT") } as Command, 41: { kind: "nav", route: glob("FX") } as Command };
  it.each([
    // blank
    ["   ", onPort, "null"],
    // 0. actions win everywhere
    ["BACK", onSurf, "back"],
    ["<", onSurf, "back"],
    ["94", onSurf, "back"],
    ["95", onPort, "export"],
    ["96", onPort, "settings"],
    ["back", onPort, "back"],
    // 1. page-local keys (only on the page that registered them)
    ["C", onSurf, "local C"],
    ["0", onSurf, "local 0"],
    ["c", onSurf, "local C"],
    ["C", onPort, "lookup C VAL"], // not a key on PORT: a ticker
    // 2. numbers: tabs on security pages
    ["3", { route: sec("AAPL") }, "nav /AAPL/SURF"],
    ["1", onSurf, "nav /AAPL/VAL"],
    ["7", { route: sec("AAPL") }, "error: No tab 7 on this page"],
    ["3.2", { route: sec("AAPL", "VAL") }, "nav /AAPL/SURF/3.2"],
    ["3.9", { route: sec("AAPL") }, "error: No tab 3.9 on this page"],
    ["1.2", { route: sec("AAPL") }, "error: No tab 1.2 on this page"],
    ["3.2", onPort, "error: No tab 3.2 on this page"],
    // numbers: rows and fields
    ["11", { route: glob("PORT"), rows }, "row 11"],
    ["41", { route: glob("PORT"), rows }, "row 41"],
    ["58", { route: glob("PORT"), rows }, "error: No row 58 on this page"],
    ["2", { route: glob("TRD"), fields: [1, 2, 3] }, "field 2"],
    ["5", onPort, "error: No row 5 on this page"],
    ["97", onPort, "error: No row 97 on this page"],
    // 3. global codes
    ["PORT", onSurf, "nav /PORT"],
    ["port", onSurf, "nav /PORT"],
    ["GIS", onPort, "nav /GEO"],
    ["ECO CPIAUCSL", onPort, "nav /ECO/CPIAUCSL"],
    ["WL ADD MSFT", onPort, "nav /WL/ADD%20MSFT"],
    ["WL", onPort, "nav /WL"],
    ["WL FOO", onPort, "error: WL expects ADD <TICKER> or DEL <TICKER> (type HELP)"],
    ["ECO A B", onPort, "error: ECO expects <SERIES> (type HELP)"],
    ["ALRT", onPort, "nav /ALRT"],
    ["AI", onPort, "nav /AI"],
    ["SURF", onPort, "error: SURF needs a security (type <TICKER> SURF)"],
    ["SURF", { route: sec("AAPL") }, "nav /AAPL/SURF"],
    ["GP", { route: sec("SHOP CN") }, "nav /SHOP%20CN/GP"],
    // 4. securities
    ["AAPL", onPort, "lookup AAPL VAL"],
    ["AAPL SURF", onPort, "lookup AAPL SURF"],
    ["AAPL SURF 3.2", onPort, "lookup AAPL SURF 3.2"],
    ["AAPL 3.2", onPort, "lookup AAPL SURF 3.2"],
    ["AAPL VAL 3.2", onPort, "error: No tab 3.2 on this page"],
    ["SHOP CN VAL", onPort, "lookup SHOP CN VAL"],
    ["SHOP.TO", onPort, "lookup SHOP.TO VAL"],
    ["^GSPC", onPort, "lookup ^GSPC VAL"],
    ["AAPL261216C00295000", onPort, "lookup AAPL261216C00295000 DES"],
    ["AAPL261216C00295000 DES", onPort, "lookup AAPL261216C00295000 DES"],
    ["AAPL261216C00295000 GP", onPort, "lookup AAPL261216C00295000 GP"],
    ["EURUSD=X GP", onPort, "lookup EURUSD=X GP"],
    ["AAPL NEWS", onPort, "lookup AAPL NEWS"],
    ["AAPL FOO", onPort, "error: Unknown code FOO (type HELP)"],
    // collisions
    ["FX", onPort, "nav /FX"],
    ["FX US", onPort, "lookup FX US VAL"],
    ["FX US VAL", onPort, "lookup FX US VAL"],
    ["C US VAL", onSurf, "lookup C US VAL"],
    // 5. error
    ["AAPL$", onPort, "error: Unknown code AAPL$ (type HELP)"],
    ["TOOLONGTICKER1", onPort, "error: Unknown code TOOLONGTICKER1 (type HELP)"],
  ] as [string, ResolveCtx, string][])("%j on %#", (line, ctx, out) => {
    expect(show(resolve(line, ctx, r))).toBe(out);
  });
});

describe("lookup messages", () => {
  const cmd = { kind: "lookup", ticker: "A", func: "VAL", label: "A" } as const;
  it("word for word", () => {
    expect(lookingUp("AAPL")).toBe("Looking up AAPL…");
    expect(show(afterLookup(cmd, { kind: "found", sec: "A" }))).toBe("nav /A/VAL");
    expect(show(afterLookup(cmd, { kind: "not_found" }))).toBe("error: No security found for A");
    expect(show(afterLookup(cmd, { kind: "ambiguous", candidates: ["A US", "A CN"] }))).toBe(
      "error: A matches several securities: A US, A CN (type one with its exchange)",
    );
    expect(show(afterLookup(cmd, { kind: "unavailable", reason: "HTTP 503" }))).toBe(
      "error: Cannot look up A right now: HTTP 503",
    );
  });
});

describe("registry", () => {
  it("no two entries share a code or alias; page keys are upper-case words of 1 to 8 letters", () => {
    const r = reg();
    expect(() => r.register({ ...(CODES[0] as (typeof CODES)[number]), code: "GIS" })).toThrow(/duplicate/);
    const bad = new Registry();
    expect(() =>
      bad.register({ ...(CODES[0] as (typeof CODES)[number]), pageKeys: [{ key: "7", label: "x", run: () => ({ kind: "back" }) }] }),
    ).toThrow(/bad page key/);
    expect(() =>
      bad.register({ ...(CODES[0] as (typeof CODES)[number]), code: "KEYS", pageKeys: [{ key: "CATEGORY", label: "x", run: () => ({ kind: "back" }) }] }),
    ).not.toThrow();
    const names = CODES.flatMap((e) => [e.code, ...(e.aliases ?? [])]);
    expect(new Set(names).size).toBe(names.length);
  });
  it("all() sorts by scope then code and tabs() are 1-6", () => {
    const r = reg();
    expect(r.all()[0]?.scope).toBe("security");
    expect(r.tabs().map((e) => e.code)).toEqual(["VAL", "OPT", "SURF", "DES", "FA", "OWN"]);
    expect(label(sec("AAPL", "SURF", "3.2"))).toBe("AAPL SURF 3.2");
  });
});

describe("page-local word commands and query keys (M3 markets pages)", () => {
  const fx: ResolveCtx = { route: { kind: "global", code: "FX", query: "bars=1H" } };
  it("BARS <SIZE> sets the bar query; a bad size names the choices", () => {
    expect(resolve("BARS 4H", fx, reg())).toEqual({ kind: "nav", route: { kind: "global", code: "FX", query: "bars=4H" } });
    expect(resolve("BARS 2H", fx, reg())).toEqual({ kind: "error", message: "BARS 15M, 1H, 4H or 1D" });
  });
  it("B cycles the bar size and 0 sets a fresh zoom token", () => {
    expect(resolve("B", fx, reg())).toEqual({ kind: "nav", route: { kind: "global", code: "FX", query: "bars=4H" } });
    const zoom = resolve("0", fx, reg());
    expect(zoom).toMatchObject({ kind: "nav", route: { kind: "global", code: "FX" } });
    expect((zoom as { route: { query: string } }).route.query).toMatch(/^bars=1H&z=\d+$/);
  });
  it("RATES W, M and Y set the comparison; 0 clears it", () => {
    const rates: ResolveCtx = { route: { kind: "global", code: "RATES", query: "" } };
    expect(resolve("M", rates, reg())).toEqual({ kind: "nav", route: { kind: "global", code: "RATES", query: "compare=1M" } });
    expect(resolve("0", rates, reg())).toEqual({ kind: "nav", route: { kind: "global", code: "RATES", query: "" } });
  });
});

describe("OCC option lookup with an exchange suffix", () => {
  it("keeps the OCC symbol as the security, so DES detects an option", () => {
    const cmd = resolve("AAPL260116C00150000", { route: null }, reg());
    expect(cmd?.kind).toBe("lookup");
    if (cmd?.kind !== "lookup") return;
    const nav = afterLookup(cmd, { kind: "found", sec: "AAPL260116C00150000 OPRA" });
    expect(nav.kind).toBe("nav");
    if (nav.kind === "nav" && nav.route.kind === "security") expect(nav.route.func).toBe("DES");
  });
});
