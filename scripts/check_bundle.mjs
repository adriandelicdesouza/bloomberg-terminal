#!/usr/bin/env node
// Bundle-size budget check (docs/spec/frontend/testing.md, "Bundle-size budget").
// Reads app/web/dist/.vite/manifest.json after `vite build`, gzips each file with Node's zlib
// and fails (exit 1) when a budget is exceeded. Node built-ins only.
//
// Usage: node scripts/check_bundle.mjs [distDir]   (default: app/web/dist)
import { existsSync, readFileSync } from "node:fs";
import { dirname, join, resolve } from "node:path";
import { fileURLToPath } from "node:url";
import { gzipSync } from "node:zlib";

const KB = 1000;
export const BUDGETS = {
  initial: 180 * KB, // shell, registry, react, react-query, tokens
  page: 60 * KB, // largest page chunk excluding charts
  echarts: 350 * KB,
  echartsGl: 300 * KB,
  maplibre: 300 * KB,
  fonts: 120 * KB,
};

/** Which budget a vendor file belongs to, by its source key or output name. */
function vendorGroup(key, file) {
  const s = `${key} ${file}`;
  if (/echarts-gl/.test(s)) return "echartsGl";
  if (/echarts|zrender/.test(s)) return "echarts";
  if (/maplibre/.test(s)) return "maplibre";
  return null;
}

/**
 * Sum gzip sizes per budget group.
 * @param {Record<string, {file: string, isEntry?: boolean, isDynamicEntry?: boolean,
 *   imports?: string[], css?: string[], assets?: string[]}>} manifest
 * @param {(file: string) => number} gzSize gzip size in bytes of an output file
 */
export function measure(manifest, gzSize) {
  const totals = { initial: 0, echarts: 0, echartsGl: 0, maplibre: 0, fonts: 0 };
  const pages = {};
  const seen = new Set();
  const count = (file, into) => {
    if (seen.has(file)) return;
    seen.add(file);
    if (/\.woff2?$/.test(file)) totals.fonts += gzSize(file);
    else into(gzSize(file));
  };

  // Initial: every entry and everything it imports statically, unless it is a chart/map vendor.
  const visit = (key) => {
    const chunk = manifest[key];
    if (!chunk) return;
    const group = vendorGroup(key, chunk.file);
    count(chunk.file, (n) => (group ? (totals[group] += n) : (totals.initial += n)));
    for (const f of [...(chunk.css ?? []), ...(chunk.assets ?? [])]) {
      count(f, (n) => (totals.initial += n));
    }
    for (const dep of chunk.imports ?? []) visit(dep);
  };
  for (const [key, chunk] of Object.entries(manifest)) if (chunk.isEntry) visit(key);

  // Lazy chunks: chart/map vendors go to their group, the rest are page chunks.
  for (const [key, chunk] of Object.entries(manifest)) {
    if (seen.has(chunk.file)) continue;
    const group = vendorGroup(key, chunk.file);
    count(chunk.file, (n) => {
      if (group) totals[group] += n;
      else pages[key] = (pages[key] ?? 0) + n;
    });
    for (const f of [...(chunk.css ?? []), ...(chunk.assets ?? [])]) {
      count(f, (n) => (pages[key] = (pages[key] ?? 0) + n));
    }
  }
  const largestPage = Object.entries(pages).sort((a, b) => b[1] - a[1])[0] ?? ["(none)", 0];
  return { ...totals, page: largestPage[1], largestPage: largestPage[0] };
}

/** Budget violations as readable lines; empty when everything fits. */
export function violations(sizes, budgets = BUDGETS) {
  return Object.entries(budgets)
    .filter(([name, limit]) => sizes[name] > limit)
    .map(([name, limit]) => {
      const where = name === "page" ? ` (${sizes.largestPage})` : "";
      return `${name}${where}: ${(sizes[name] / KB).toFixed(1)} kB gzip > ${limit / KB} kB budget`;
    });
}

function main() {
  const here = dirname(fileURLToPath(import.meta.url));
  const dist = resolve(process.argv[2] ?? join(here, "..", "app", "web", "dist"));
  const manifestPath = join(dist, ".vite", "manifest.json");
  if (!existsSync(manifestPath)) {
    console.error(`check_bundle: no manifest at ${manifestPath} (run vite build with build.manifest)`);
    process.exit(2);
  }
  const manifest = JSON.parse(readFileSync(manifestPath, "utf8"));
  const sizes = measure(manifest, (file) => gzipSync(readFileSync(join(dist, file))).length);
  for (const name of Object.keys(BUDGETS)) {
    console.log(`${name.padEnd(10)} ${(sizes[name] / KB).toFixed(1).padStart(7)} kB / ${BUDGETS[name] / KB} kB`);
  }
  const bad = violations(sizes);
  if (bad.length) {
    console.error(`check_bundle: budget exceeded\n  ${bad.join("\n  ")}`);
    process.exit(1);
  }
  console.log("check_bundle: ok");
}

if (process.argv[1] && resolve(process.argv[1]) === fileURLToPath(import.meta.url)) main();
