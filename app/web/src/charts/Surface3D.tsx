// SURF 3.2: the 3D implied-volatility surface (charts.md, "SURF 3D surface"). Heights are the API's own grid
// cells; a cell that is not ok or stale is left out (a hole), never filled. The browser computes nothing.
import { useEffect, useRef } from "react";

import type { Val } from "../api/val";
import { hex, ivRamp } from "../theme/tokens";
import { HiddenTable, type DataTableSpec } from "./Chart";
import { num } from "./options";

export interface Surface3DProps {
  ariaLabel: string;
  height?: number;
  /** x labels (moneyness or delta) and y labels (tenors or expiries), as the API gave them. */
  cols: string[];
  rows: string[];
  cells: Val[][];
  legend: { min: string; max: string };
  format: (s: string) => string;
  axisTitles: { x: string; y: string; z: string };
  /** Per row, the IV at the ATM column, as the API gave it. Drawn as a line along the surface. */
  atm?: (string | null)[];
  /** Quoted points the fit used: row index, strike as % of forward, IV. Drawn as dots. */
  quotes?: { row: number; x: string; iv: string }[];
  /** Same shape as cells: true where the cell lies outside the quoted strikes (shaded). */
  extrapolated?: boolean[][];
}

/** True when this browser can create a WebGL context. */
export function webglAvailable(): boolean {
  try {
    const c = document.createElement("canvas");
    return !!(c.getContext("webgl2") ?? c.getContext("webgl"));
  } catch {
    return false;
  }
}

export function surfaceTable(p: Pick<Surface3DProps, "cols" | "rows" | "cells" | "format">): DataTableSpec {
  return {
    columns: ["", ...p.cols],
    rows: p.rows.map((r, i) => [r, ...p.cols.map((_, j) => { const v = p.cells[i]?.[j]; return v && (v.status === "ok" || v.status === "stale") ? p.format(String(v.value)) : "n/a"; })]),
  };
}

/** Surface data as [x index, y index, z]; positions are plot coordinates only. Missing cells are omitted. */
export function surfacePoints(cols: string[], cells: Val[][], xs?: number[], ys?: number[]): [number, number, number][] {
  const pts: [number, number, number][] = [];
  cells.forEach((row, yi) =>
    cols.forEach((_, xi) => {
      const v = row[xi];
      if (v && (v.status === "ok" || v.status === "stale")) pts.push([xs?.[xi] ?? xi, ys?.[yi] ?? yi, num(String(v.value))]);
    }),
  );
  return pts;
}

/** Numbers behind axis labels like "95%" or "30D", or null when any label is not a number (then the axis is by position). */
export function labelValues(labels: string[]): number[] | null {
  const vals = labels.map((l) => /^-?\d+(\.\d+)?[%D]?$/.test(l) ? num(l.replace(/[%D]$/, "")) : Number.NaN);
  return vals.length > 1 && vals.every((v) => Number.isFinite(v)) && vals.every((v, i) => i === 0 || v > (vals[i - 1] as number)) ? vals : null;
}

/** Index of the at-the-money column: 100% of forward, or the 50 delta bucket. */
export function atmIndex(cols: string[]): number {
  return cols.findIndex((c) => c === "100%" || c === "50");
}

/** Fractional x position of a strike (% of forward) between the labelled columns, or null outside them. */
export function xPosition(cols: string[], pct: string): number | null {
  const xs = cols.map((c) => num(c.replace("%", "")));
  const v = num(pct);
  for (let i = 1; i < xs.length; i++) {
    const a = xs[i - 1] as number;
    const b = xs[i] as number;
    if (v >= a && v <= b) return i - 1 + (b === a ? 0 : (v - a) / (b - a));
  }
  return null;
}

/** ATM line points [x, y, z]; rows without an ATM value are left out. */
export function atmPoints(cols: string[], atm: (string | null)[], xs?: number[], ys?: number[]): [number, number, number][] {
  const i = atmIndex(cols);
  if (i < 0) return [];
  return atm.flatMap((v, y) => (v === null ? [] : [[xs?.[i] ?? i, ys?.[y] ?? y, num(v)] as [number, number, number]]));
}

/** Quote dots [x, y, z]; a quote outside the column range is not drawn. */
export function quotePoints(cols: string[], quotes: { row: number; x: string; iv: string }[], xs?: number[], ys?: number[]): [number, number, number][] {
  return quotes.flatMap((q) => {
    // On a numeric axis the strike is its own position; otherwise it sits between the labelled columns.
    const x = xs ? (num(q.x) >= (xs[0] as number) && num(q.x) <= (xs[xs.length - 1] as number) ? num(q.x) : null) : xPosition(cols, q.x);
    return x === null ? [] : [[x, ys?.[q.row] ?? q.row, num(q.iv)] as [number, number, number]];
  });
}

/** Extrapolated cells plus the nearest quoted cell in each row, so the shaded patch joins the surface. */
export function extrapolatedPoints(cols: string[], cells: Val[][], extrapolated: boolean[][], xs?: number[], ys?: number[]): [number, number, number][] {
  const pts: [number, number, number][] = [];
  const usable = (v: Val | undefined) => !!v && (v.status === "ok" || v.status === "stale");
  cells.forEach((row, yi) =>
    cols.forEach((_, xi) => {
      const v = row[xi];
      if (!usable(v)) return;
      const flags = extrapolated[yi] ?? [];
      const edge = !flags[xi] && (flags[xi - 1] === true || flags[xi + 1] === true);
      if (flags[xi] || edge) pts.push([xs?.[xi] ?? xi, ys?.[yi] ?? yi, num(String((v as { value: string }).value))]);
    }),
  );
  return pts;
}

export function surfaceOption(p: Surface3DProps) {
  // Numeric labels (95%, 30D) give true proportional axes; anything else (delta buckets, 1M) stays by position.
  const xs = labelValues(p.cols) ?? undefined;
  const ys = labelValues(p.rows) ?? undefined;
  const atm = atmPoints(p.cols, p.atm ?? [], xs, ys);
  const dots = quotePoints(p.cols, p.quotes ?? [], xs, ys);
  const lo = num(p.legend.min);
  const hi = num(p.legend.max);
  const pad = (hi - lo) * 0.1 || 0.01;
  const lift = (hi - lo) * 0.004;
  // The ATM line and the quote dots sit a hair above the surface so the surface does not hide them.
  const raise = (pts: [number, number, number][]) => pts.map(([x, y, z]) => [x, y, z + lift * 4]);
  const shaded = extrapolatedPoints(p.cols, p.cells, p.extrapolated ?? [], xs, ys);
  // WebGL text and lines are drawn on a canvas, which cannot resolve CSS variables, so this builder uses hex values.
  const axisLine = { lineStyle: { color: hex("chart.axis") } };
  const label = { show: true, interval: 0, textStyle: { color: hex("text.value"), fontSize: 12 } };
  const title = { color: hex("text.label"), fontSize: 13, fontWeight: "bold" };
  return {
    animation: false,
    visualMap: { show: false, seriesIndex: [0], dimension: 2, min: num(p.legend.min), max: num(p.legend.max), inRange: { color: [...ivRamp].reverse() } },
    grid3D: {
      boxWidth: 100,
      boxDepth: 80,
      viewControl: { projection: "perspective", alpha: 25, beta: 40, distance: 200, zoomSensitivity: 0 },
      light: { main: { intensity: 1.2 }, ambient: { intensity: 0.4 } },
      axisLine,
      axisPointer: { show: true },
    },
    xAxis3D: xs
      ? { type: "value", min: xs[0], max: xs[xs.length - 1], name: p.axisTitles.x, nameGap: 28, nameTextStyle: title, axisLabel: { ...label, formatter: (v: number) => `${v}%` } }
      : { type: "category", data: p.cols, name: p.axisTitles.x, nameGap: 28, nameTextStyle: title, axisLabel: label },
    yAxis3D: ys
      ? { type: "value", min: ys[0], max: ys[ys.length - 1], name: p.axisTitles.y, nameGap: 32, nameTextStyle: title, axisLabel: { ...label, formatter: (v: number) => `${v}D` } }
      : { type: "category", data: p.rows, name: p.axisTitles.y, nameGap: 32, nameTextStyle: title, axisLabel: label },
    zAxis3D: { type: "value", min: Math.max(0, lo - pad), max: hi + pad, name: p.axisTitles.z, nameGap: 22, nameTextStyle: title, axisLabel: { ...label, formatter: (v: number) => p.format(String(v)) } },
    series: [
      {
        type: "surface",
        data: surfacePoints(p.cols, p.cells, xs, ys),
        shading: "color",
        wireframe: { show: true, lineStyle: { color: hex("bg.base"), width: 0.5 } },
      },
      ...((p.extrapolated ?? []).some((r) => r.some(Boolean))
        ? [
            {
              type: "surface",
              name: "extrapolated",
              // Lifted by a hair so it does not fight the main surface for the same pixels (plot position only).
              data: shaded.map(([x, y, z]) => [x, y, z + lift]),
              shading: "color",
              itemStyle: { color: hex("bg.extrapolated"), opacity: 0.5 },
              wireframe: { show: false },
            },
          ]
        : []),
      ...(atm.length > 0
        ? [{ type: "line3D", name: "ATM", data: raise(atm), lineStyle: { width: 4, color: hex("text.atm") } }]
        : []),
      ...(dots.length > 0
        ? [{ type: "scatter3D", name: "quotes", data: raise(dots), symbolSize: 6, itemStyle: { color: hex("chart.quoteDot"), opacity: 1 } }]
        : []),
    ],
  };
}

type Instance = { setOption: (o: unknown, notMerge?: boolean) => void; dispatchAction: (a: Record<string, unknown>) => void; dispose: () => void };

export function Surface3D(p: Surface3DProps & { onReady?: (api: { reset: () => void }) => void }) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useRef<Instance | null>(null);
  const table = surfaceTable(p);
  useEffect(() => {
    if (!el.current) return undefined;
    let disposed = false;
    void import("./echarts-gl").then(({ echarts }) => {
      if (disposed || !el.current) return;
      const inst = echarts.init(el.current) as unknown as Instance;
      chart.current = inst;
      inst.setOption({ ...surfaceOption(p), aria: { enabled: true, label: { description: p.ariaLabel } } }, true);
      // 0 resets the camera to the spec defaults.
      p.onReady?.({ reset: () => inst.setOption({ grid3D: { viewControl: { alpha: 25, beta: 40, distance: 200 } } }) });
    });
    return () => {
      disposed = true;
      chart.current?.dispose();
      chart.current = null;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps -- the chart is rebuilt when the data changes below
  }, []);
  useEffect(() => {
    chart.current?.setOption(surfaceOption(p), true);
  });
  return (
    <div style={{ position: "relative" }}>
      <div ref={el} role="img" aria-label={p.ariaLabel} tabIndex={0} style={{ height: p.height ?? 640, width: "100%" }} />
      <HiddenTable table={table} caption={p.ariaLabel} />
    </div>
  );
}
