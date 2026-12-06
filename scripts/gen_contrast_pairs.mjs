#!/usr/bin/env node
// Generate app/web/src/theme/contrast-pairs.json from the contrast tables in
// docs/spec/frontend/tokens.md (allowed and forbidden pairs). Node built-ins only.
// Usage: node scripts/gen_contrast_pairs.mjs [--check]
import { readFileSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

const root = join(dirname(fileURLToPath(import.meta.url)), "..");
const spec = join(root, "docs/spec/frontend/tokens.md");
const out = join(root, "app/web/src/theme/contrast-pairs.json");

const tokens = (cell) => [...cell.matchAll(/`((?:text|bg|chart)\.\w+)`/g)].map((m) => m[1]);

/** Rows of the markdown table that follows `heading` (a line that starts with it). */
function tableAfter(md, heading) {
  const lines = md.split("\n");
  const start = lines.findIndex((l) => l.startsWith(heading));
  if (start < 0) throw new Error(`heading not found: ${heading}`);
  const rows = [];
  let inTable = false;
  for (const line of lines.slice(start + 1)) {
    if (line.startsWith("|")) inTable = true;
    else if (inTable) break;
    else continue;
    const cells = line.split("|").slice(1, -1).map((c) => c.trim());
    if (cells[0] === "Text" || /^-+$/.test(cells[0] ?? "")) continue;
    rows.push(cells);
  }
  return rows;
}

function pairs(rows) {
  const result = [];
  let lastText = null;
  for (const [textCell, bgCell, ratioCell] of rows) {
    // The first listed token is the text token; a bracketed alias such as (`text.tab`) is ignored.
    const text = tokens(textCell)[0] ?? lastText;
    lastText = text;
    const ratio = /([\d.]+):1/.exec(ratioCell)?.[1];
    for (const bg of tokens(bgCell)) result.push({ text, bg, ratio });
  }
  return result;
}

export function generate(md) {
  return {
    source: "docs/spec/frontend/tokens.md",
    allowed: pairs(tableAfter(md, "## Contrast table")),
    forbidden: pairs(tableAfter(md, "**Forbidden pairs**")),
  };
}

const json = JSON.stringify(generate(readFileSync(spec, "utf8")), null, 2) + "\n";
if (process.argv.includes("--check")) {
  if (readFileSync(out, "utf8") !== json) {
    console.error("contrast-pairs.json is out of date: run node scripts/gen_contrast_pairs.mjs");
    process.exit(1);
  }
} else {
  writeFileSync(out, json);
}
