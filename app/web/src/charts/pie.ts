// Pure helpers for the PORT allocation pie. Geometry only: the percentages come from the API
// (Val strings) and are never recomputed here. Groups without an ok percentage are skipped and reported.
import type { Val } from "../api/val";

export interface PieInput {
  bucket: string;
  current_pct: Val<string>;
  mv_usd?: Val<string>;
}

export type SliceColour = "chart.s1" | "chart.s2" | "chart.s3" | "chart.s4" | "chart.s5";

export interface PieSlice {
  bucket: string;
  pct: string;
  /** Value text, or null when the API did not supply an ok value for the group. */
  value: string | null;
  /** Angles in radians from 12 o'clock, clockwise. */
  start: number;
  end: number;
  colour: SliceColour;
}

export interface PieLayout {
  slices: PieSlice[];
  skipped: string[];
}

const COLOURS: readonly SliceColour[] = ["chart.s1", "chart.s2", "chart.s3", "chart.s4", "chart.s5"];

/** Slices over the groups with an ok percentage; the rest are named in `skipped`. */
export function pieLayout(rows: PieInput[]): PieLayout {
  const usable: { row: PieInput; share: number; pct: string }[] = [];
  const skipped: string[] = [];
  for (const row of rows) {
    const v = row.current_pct;
    if (v.status === "ok" && Number.isFinite(Number(v.value)) && Number(v.value) > 0) {
      usable.push({ row, share: Number(v.value), pct: v.value });
    } else {
      skipped.push(row.bucket);
    }
  }
  const total = usable.reduce((s, u) => s + u.share, 0);
  let angle = 0;
  const slices: PieSlice[] = usable.map((u, i) => {
    const start = angle;
    angle += (u.share / total) * 2 * Math.PI;
    const mv = u.row.mv_usd && u.row.mv_usd.status === "ok" ? u.row.mv_usd.value : null;
    return { bucket: u.row.bucket, pct: u.pct, value: mv, start, end: angle, colour: COLOURS[i % COLOURS.length] as SliceColour };
  });
  return { slices, skipped };
}

/** SVG path for one pie wedge centred on (cx, cy). A full circle is drawn as two half arcs. */
export function wedgePath(cx: number, cy: number, r: number, start: number, end: number): string {
  const sweep = end - start;
  if (sweep >= 2 * Math.PI - 1e-9) {
    return `M ${cx} ${cy - r} A ${r} ${r} 0 1 1 ${cx} ${cy + r} A ${r} ${r} 0 1 1 ${cx} ${cy - r} Z`;
  }
  const p = (a: number) => `${(cx + r * Math.sin(a)).toFixed(3)} ${(cy - r * Math.cos(a)).toFixed(3)}`;
  const large = sweep > Math.PI ? 1 : 0;
  return `M ${cx} ${cy} L ${p(start)} A ${r} ${r} 0 ${large} 1 ${p(end)} Z`;
}

export interface HoldingInput {
  display_name: string;
  pct: Val<string>;
}

export interface HoldingSegment {
  name: string;
  /** Share of the bucket's total, as text for a width style (e.g. "41.2%"). Never recomputed by the page. */
  width: string;
  pct: string;
  colour: SliceColour;
}

export interface BucketBarLayout {
  segments: HoldingSegment[];
  skipped: string[];
}

/**
 * One bucket's holdings as a stacked bar. Each holding's width is its share of the bucket's
 * percentage (member pct / bucket pct), so the bar fills the bucket's width in the allocation.
 * Holdings without an ok percentage are skipped and named.
 */
export function bucketBarLayout(members: HoldingInput[], bucketPct: Val<string>): BucketBarLayout {
  const segments: HoldingSegment[] = [];
  const skipped: string[] = [];
  const total = bucketPct.status === "ok" ? Number(bucketPct.value) : NaN;
  const usable = members.filter((m) => {
    const ok = m.pct.status === "ok" && Number.isFinite(Number(m.pct.value)) && Number(m.pct.value) > 0;
    if (!ok) skipped.push(m.display_name);
    return ok;
  });
  usable.forEach((m, i) => {
    const share = Number(m.pct.status === "ok" ? m.pct.value : 0);
    const width = Number.isFinite(total) && total > 0 ? Math.min(100, (share / total) * 100) : 0;
    segments.push({ name: m.display_name, width: `${width.toFixed(2)}%`, pct: m.pct.status === "ok" ? m.pct.value : "", colour: COLOURS[i % COLOURS.length] as SliceColour });
  });
  return { segments, skipped };
}
