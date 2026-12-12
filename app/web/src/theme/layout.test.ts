// #603: the page must not force a fixed 1280px minimum width, or tablet and phone views clip and overflow.
import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { describe, expect, it } from "vitest";

import { layout } from "./tokens";

describe("responsive layout", () => {
  it("does not set a 1280px minimum width on the page", () => {
    const css = readFileSync(resolve(__dirname, "tokens.css"), "utf8");
    expect(css).not.toMatch(/min-width:\s*1280px/);
    expect("minWidth" in layout).toBe(false);
  });
});
