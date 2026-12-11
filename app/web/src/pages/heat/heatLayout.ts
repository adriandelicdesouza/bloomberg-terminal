// Treemap layout for HEAT (squarified, Bruls et al.). Pure functions, no DOM.
import { heatRgb } from "../../theme/tokens";
// Coordinates are in the caller's box; HeatPage uses a 0..1000 box and scales to percent.

export interface LayoutItem {
  id: string;
  weight: number;
}

export interface Rect {
  id: string;
  x: number;
  y: number;
  w: number;
  h: number;
}

interface Box {
  x: number;
  y: number;
  w: number;
  h: number;
}

interface Scaled {
  id: string;
  area: number;
}

function worst(row: Scaled[], side: number): number {
  if (row.length === 0) return Infinity;
  const s = row.reduce((a, r) => a + r.area, 0);
  const mx = Math.max(...row.map((r) => r.area));
  const mn = Math.min(...row.map((r) => r.area));
  return Math.max((side * side * mx) / (s * s), (s * s) / (side * side * mn));
}

function layoutRow(row: Scaled[], box: Box, out: Rect[]): Box {
  const s = row.reduce((a, r) => a + r.area, 0);
  if (box.w >= box.h) {
    // Row becomes a column on the left edge.
    const colW = s / box.h;
    let y = box.y;
    for (const r of row) {
      const h = r.area / colW;
      out.push({ id: r.id, x: box.x, y, w: colW, h });
      y += h;
    }
    return { x: box.x + colW, y: box.y, w: box.w - colW, h: box.h };
  }
  // Row runs along the top edge.
  const rowH = s / box.w;
  let x = box.x;
  for (const r of row) {
    const w = r.area / rowH;
    out.push({ id: r.id, x, y: box.y, w, h: rowH });
    x += w;
  }
  return { x: box.x, y: box.y + rowH, w: box.w, h: box.h - rowH };
}

/** Squarified treemap. Items with value <= 0 or not finite get no rectangle. */
export function squarify(items: LayoutItem[], box: Box): Rect[] {
  const list = items
    .filter((i) => Number.isFinite(i.weight) && i.weight > 0)
    .sort((a, b) => b.weight - a.weight);
  const total = list.reduce((s, i) => s + i.weight, 0);
  if (list.length === 0 || total <= 0 || box.w <= 0 || box.h <= 0) return [];
  const scale = (box.w * box.h) / total;
  const scaled: Scaled[] = list.map((i) => ({ id: i.id, area: i.weight * scale }));
  const out: Rect[] = [];
  let rest: Box = { ...box };
  let row: Scaled[] = [];
  let idx = 0;
  while (idx < scaled.length) {
    const side = Math.min(rest.w, rest.h);
    const cand = scaled[idx];
    if (cand === undefined) break;
    if (row.length === 0 || worst([...row, cand], side) <= worst(row, side)) {
      row.push(cand);
      idx += 1;
    } else {
      rest = layoutRow(row, rest, out);
      row = [];
    }
  }
  if (row.length > 0) layoutRow(row, rest, out);
  return out;
}

export interface Group {
  key: string;
  items: LayoutItem[];
}

export interface GroupedRects {
  groups: Rect[];
  items: Rect[];
}

/** Two-level treemap: groups (e.g. sectors) sized by their total, items laid out inside each. */
export function groupedSquarify(groups: Group[], box: Box): GroupedRects {
  const totals = groups.map((g) => ({ id: g.key, weight: g.items.reduce((s, i) => s + Math.max(0, i.weight), 0) }));
  const groupRects = squarify(totals, box);
  const items: Rect[] = [];
  for (const gr of groupRects) {
    const group = groups.find((g) => g.key === gr.id);
    if (!group) continue;
    items.push(...squarify(group.items, { x: gr.x, y: gr.y, w: gr.w, h: gr.h }));
  }
  return { groups: groupRects, items };
}

const FULL_SCALE_PCT = 3;
const UNAVAILABLE = heatRgb.unavailable;
export const UNAVAILABLE_COLOUR = `rgb(${UNAVAILABLE.join(", ")})`;

/** Tile colour from % change: green up, red down, saturating at +/-3%. Null is grey (unavailable). */
export function colourFor(chgPct: number | null): string {
  if (chgPct === null || !Number.isFinite(chgPct)) return UNAVAILABLE_COLOUR;
  const t = Math.max(-1, Math.min(1, chgPct / FULL_SCALE_PCT));
  const end: readonly number[] = t >= 0 ? heatRgb.up : heatRgb.down;
  const k = Math.abs(t);
  const c = heatRgb.neutral.map((n, i) => Math.round(n + ((end[i] ?? n) - n) * k));
  return `rgb(${c[0]}, ${c[1]}, ${c[2]})`;
}
