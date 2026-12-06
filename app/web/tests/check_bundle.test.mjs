import { describe, expect, it } from "vitest";

import { BUDGETS, measure, violations } from "../../../scripts/check_bundle.mjs";

const KB = 1000;
// A fake manifest: entry + react vendor, one page chunk, lazy echarts and a font.
const manifest = {
  "index.html": { file: "assets/index.js", isEntry: true, imports: ["_react.js"], css: ["assets/index.css"] },
  "_react.js": { file: "assets/react.js" },
  "src/pages/PORT.tsx": { file: "assets/PORT.js", isDynamicEntry: true, imports: ["_react.js"] },
  "node_modules/echarts/core.js": { file: "assets/echarts.js", isDynamicEntry: true },
  "src/font.css": { file: "assets/font.css", assets: ["assets/mono.woff2"] },
};

function sizes(map) {
  return (file) => map[file] ?? 0;
}

describe("check_bundle", () => {
  it("groups files into budgets", () => {
    const s = measure(manifest, sizes({
      "assets/index.js": 50 * KB, "assets/react.js": 60 * KB, "assets/index.css": 5 * KB,
      "assets/PORT.js": 20 * KB, "assets/echarts.js": 300 * KB, "assets/mono.woff2": 40 * KB,
    }));
    expect(s.initial).toBe(115 * KB); // react counted once, in initial
    expect(s.page).toBe(20 * KB);
    expect(s.largestPage).toBe("src/pages/PORT.tsx");
    expect(s.echarts).toBe(300 * KB);
    expect(s.fonts).toBe(40 * KB);
    expect(violations(s)).toEqual([]);
  });

  it("fails when a budget is exceeded", () => {
    const s = measure(manifest, sizes({
      "assets/index.js": 150 * KB, "assets/react.js": 60 * KB, "assets/PORT.js": 61 * KB,
    }));
    const bad = violations(s);
    expect(bad).toHaveLength(2);
    expect(bad[0]).toMatch(/^initial: 210\.0 kB gzip > 180 kB budget/);
    expect(bad[1]).toMatch(/page \(src\/pages\/PORT\.tsx\)/);
    expect(BUDGETS.page).toBe(60 * KB);
  });
});
