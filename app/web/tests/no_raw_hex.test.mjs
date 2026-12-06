import { readdirSync, readFileSync, statSync } from "node:fs";
import { join } from "node:path";
import { fileURLToPath } from "node:url";
import { describe, expect, it } from "vitest";

const src = fileURLToPath(new URL("../src/", import.meta.url));

function files(dir) {
  return readdirSync(dir).flatMap((n) => {
    const p = join(dir, n);
    return statSync(p).isDirectory() ? files(p) : [p];
  });
}

describe("tokens only", () => {
  it("no raw hex colours outside src/theme", () => {
    const offenders = files(src)
      .filter((p) => /\.(ts|tsx|css)$/.test(p) && !p.includes(`${join(src, "theme")}`))
      .flatMap((p) =>
        readFileSync(p, "utf8")
          .replace(/\/\*[\s\S]*?\*\//g, "") // comments may cite issues (#117)
          .split("\n")
          .map((l) => l.replace(/\/\/.*$/, ""))
          .filter((l) => /#[0-9a-fA-F]{3,8}\b/.test(l))
          .map((l) => `${p}: ${l.trim()}`),
      );
    expect(offenders).toEqual([]);
  });
});
