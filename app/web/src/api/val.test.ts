import { describe, expect, it } from "vitest";

import { display, fromWire, isOk, reason, toVal, type Val } from "./val";

const fmt = (s: string) => `[${s}]`;
const ok: Val = { status: "ok", value: "1.50", source: "t", as_of: "2026-12-05" };
const stale: Val = { status: "stale", value: "1.50", source: "t", as_of: "2026-12-01", reason: "old" };
const unavailable: Val = { status: "unavailable", reason: "no source" };
const warming: Val = { status: "warming_up", reason: "needs 1Y" };

describe("display", () => {
  it("formats only ok values", () => {
    expect(display(ok, fmt)).toBe("[1.50]");
  });
  it.each([
    ["stale", stale],
    ["unavailable", unavailable],
    ["warming_up", warming],
  ])("returns n/a for %s and never formats it", (_name, v) => {
    let called = false;
    expect(
      display(v, (s) => {
        called = true;
        return fmt(s);
      }),
    ).toBe("n/a");
    expect(called).toBe(false);
  });
});

describe("isOk and reason", () => {
  it("isOk is true only for ok", () => {
    expect(isOk(ok)).toBe(true);
    expect(isOk(stale)).toBe(false);
    expect(isOk(unavailable)).toBe(false);
  });
  it("reason is null for ok and the reason otherwise", () => {
    expect(reason(ok)).toBeNull();
    expect(reason(unavailable)).toBe("no source");
    expect(reason(stale)).toBe("old");
  });
});

describe("fromWire", () => {
  it("narrows an ok wire value and keeps only known flags", () => {
    expect(fromWire({ status: "ok", value: "2", source: "s", as_of: "2026-12-05", flags: ["venue_gap", "bogus"] })).toEqual({
      status: "ok",
      value: "2",
      source: "s",
      as_of: "2026-12-05",
      flags: ["venue_gap"],
    });
  });
  it("keeps a stale value with its reason", () => {
    expect(fromWire({ status: "stale", value: "1", source: "s", as_of: "2026-12-01", reason: "job failed" })).toMatchObject({ status: "stale", value: "1", reason: "job failed" });
  });
  it("never invents a value for ok with a null value, and keeps the API reason otherwise", () => {
    expect(fromWire({ status: "ok", value: null })).toEqual({ status: "unavailable", reason: "no value" });
    expect(fromWire({ status: "unavailable", reason: "no source" })).toEqual({ status: "unavailable", reason: "no source" });
    expect(fromWire({ status: "warming_up", reason: "needs 1Y" })).toEqual({ status: "warming_up", reason: "needs 1Y" });
  });
});

describe("blank API values", () => {
  it("treats an ok status with an empty string as unavailable, never a decimal to parse", () => {
    expect(fromWire({ status: "ok", value: "", source: "FRED", as_of: "2026-12-01" }).status).toBe("unavailable");
    expect(fromWire({ status: "ok", value: "   ", source: "FRED", as_of: "2026-12-01" }).status).toBe("unavailable");
    expect(toVal("").status).toBe("unavailable");
  });
});
