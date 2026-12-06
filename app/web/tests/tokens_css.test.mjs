import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

import { color } from "../src/theme/tokens";

describe("tokens.ts and tokens.css hold identical values", () => {
  const css = readFileSync(fileURLToPath(new URL("../src/theme/tokens.css", import.meta.url)), "utf8");
  const declared = Object.fromEntries(
    [...css.matchAll(/--([a-z0-9-]+):\s*([^;]+);/g)].map((m) => [m[1], m[2].trim()]),
  );
  const ts = Object.entries(color).flatMap(([group, map]) =>
    Object.entries(map).map(([name, value]) => [`${group}-${name.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)}`, value]),
  );
  it.each(ts)("--%s", (name, value) => {
    expect(declared[name]).toBe(value);
  });
  it("css declares no colour that tokens.ts lacks", () => {
    const tsNames = new Set(ts.map(([n]) => n));
    const cssColours = Object.entries(declared).filter(([, v]) => v.startsWith("#")).map(([n]) => n);
    expect(cssColours.filter((n) => !tsNames.has(n))).toEqual([]);
  });
});
