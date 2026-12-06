import { readdirSync, readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

describe("no Number maths on money", () => {
  it("format/ never calls parseFloat or Number() on input strings", () => {
    const dir = fileURLToPath(new URL("../src/format/", import.meta.url));
    const offenders = readdirSync(dir)
      .filter((n) => n.endsWith(".ts") && !n.endsWith(".test.ts"))
      .flatMap((n) =>
        readFileSync(dir + n, "utf8")
          .split("\n")
          .filter((l) => /parseFloat|parseInt|Number\(|\+\s*s\b/.test(l) && !/single digit/.test(l))
          .map((l) => `${n}: ${l.trim()}`),
      );
    expect(offenders).toEqual([]);
  });
});
