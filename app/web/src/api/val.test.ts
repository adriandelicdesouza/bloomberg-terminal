import { describe, expect, it } from "vitest";

import { display, isOk, reason, type Val } from "./val";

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
