import { describe, expect, it } from "vitest";

import { STYLE_PAIRS } from "../design/styles";
import { contrast } from "./contrast";
import pairs from "./contrast-pairs.json";
import { hex, type ColorToken } from "./tokens";

const MIN = 4.5;
const key = (text: string, bg: string) => `${text} on ${bg}`;
const allowed = new Set(pairs.allowed.map((p) => key(p.text, p.bg)));
const forbidden = new Set(pairs.forbidden.map((p) => key(p.text, p.bg)));

describe("token contrast (tokens.md, D19)", () => {
  it.each(pairs.allowed)("$text on $bg >= 4.5:1 and matches the table ($ratio)", ({ text, bg, ratio }) => {
    const r = contrast(hex(text as ColorToken), hex(bg as ColorToken));
    console.log(`${key(text, bg)}: ${r.toFixed(2)}:1`);
    expect(r).toBeGreaterThanOrEqual(MIN);
    expect(r.toFixed(2)).toBe(ratio);
  });

  it.each(pairs.forbidden)("forbidden $text on $bg stays below 4.5:1 ($ratio)", ({ text, bg, ratio }) => {
    const r = contrast(hex(text as ColorToken), hex(bg as ColorToken));
    expect(r).toBeLessThan(MIN);
    expect(r.toFixed(2)).toBe(ratio);
  });

  it("every component pair is allowed and none is forbidden", () => {
    const used = Object.entries(STYLE_PAIRS).flatMap(([component, list]) =>
      list.map(([text, bg]) => ({ component, pair: key(text, bg) })),
    );
    expect(used.filter((u) => forbidden.has(u.pair))).toEqual([]);
    expect(used.filter((u) => !allowed.has(u.pair))).toEqual([]);
  });

  it("detects a forbidden pair (text.down on bg.tableHeader)", () => {
    expect(forbidden.has(key("text.down", "bg.tableHeader"))).toBe(true);
    expect(allowed.has(key("text.down", "bg.tableHeader"))).toBe(false);
  });
});
