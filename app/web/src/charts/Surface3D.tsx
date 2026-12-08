// SURF 3.2: the 3D implied-volatility surface (charts.md, "SURF 3D surface"). Heights are the API's own grid
// cells; a cell that is not ok or stale is left out (a hole), never filled. The browser computes nothing.
import { useEffect, useRef } from "react";

import type { Val } from "../api/val";
import { cssVar, ivRamp } from "../theme/tokens";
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
export function surfacePoints(cols: string[], cells: Val[][]): [number, number, number][] {
  const pts: [number, number, number][] = [];
  cells.forEach((row, yi) =>
    cols.forEach((_, xi) => {
      const v = row[xi];
      if (v && (v.status === "ok" || v.status === "stale")) pts.push([xi, yi, num(String(v.value))]);
    }),
  );
  return pts;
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
export function atmPoints(cols: string[], atm: (string | null)[]): [number, number, number][] {
  const x = atmIndex(cols);
  if (x < 0) return [];
  return atm.flatMap((v, y) => (v === null ? [] : [[x, y, num(v)] as [number, number, number]]));
}

/** Quote dots [x, y, z]; a quote outside the column range is not drawn. */
export function quotePoints(cols: string[], quotes: { row: number; x: string; iv: string }[]): [number, number, number][] {
  return quotes.flatMap((q) => {
    const x = xPosition(cols, q.x);
    return x === null ? [] : [[x, q.row, num(q.iv)] as [number, number, number]];
  });
}

/** Extrapolated cells plus the nearest quoted cell in each row, so the shaded patch joins the surface. */
export function extrapolatedPoints(cols: string[], cells: Val[][], extrapolated: boolean[][]): [number, number, number][] {
  const pts: [number, number, number][] = [];
  const usable = (v: Val | undefined) => !!v && (v.status === "ok" || v.status === "stale");
  cells.forEach((row, yi) =>
    cols.forEach((_, xi) => {
      const v = row[xi];
      if (!usable(v)) return;
      const flags = extrapolated[yi] ?? [];
      const edge = !flags[xi] && (flags[xi - 1] === true || flags[xi + 1] === true);
      if (flags[xi] || edge) pts.push([xi, yi, num(String((v as { value: string }).value))]);
    }),
  );
  return pts;
}

export function surfaceOption(p: Surface3DProps) {
  const atm = atmPoints(p.cols, p.atm ?? []);
  const dots = quotePoints(p.cols, p.quotes ?? []);
  const shaded = extrapolatedPoints(p.cols, p.cells, p.extrapolated ?? []);
  const axisLine = { lineStyle: { color: cssVar("chart.axis") } };
  const label = { textStyle: { color: cssVar("text.label") } };
  return {
    animation: false,
    visualMap: { show: false, dimension: 2, min: num(p.legend.min), max: num(p.legend.max), inRange: { color: [...ivRamp].reverse() } },
    grid3D: {
      boxWidth: 100,
      boxDepth: 80,
      viewControl: { projection: "perspective", alpha: 25, beta: 40, distance: 200, zoomSensitivity: 0 },
      light: { main: { intensity: 1.2 }, ambient: { intensity: 0.4 } },
      axisLine,
      axisLabel: label,
      axisPointer: { show: true },
    },
    xAxis3D: { type: "category", data: p.cols, name: p.axisTitles.x, nameTextStyle: label.textStyle },
    yAxis3D: { type: "category", data: p.rows, name: p.axisTitles.y, nameTextStyle: label.textStyle },
    zAxis3D: { type: "value", name: p.axisTitles.z, nameTextStyle: label.textStyle, axisLabel: { formatter: (v: number) => p.format(String(v)) } },
    series: [
      {
        type: "surface",
        data: surfacePoints(p.cols, p.cells),
        shading: "color",
        wireframe: { show: true, lineStyle: { color: cssVar("bg.base"), width: 0.5 } },
      },
      ...(shaded.some(([x, y]) => p.extrapolated?.[y]?.[x])
        ? [
            {
              type: "surface",
              name: "extrapolated",
              data: shaded,
              shading: "color",
              itemStyle: { color: cssVar("bg.extrapolated"), opacity: 0.6 },
              wireframe: { show: false },
            },
          ]
        : []),
      ...(atm.length > 0
        ? [{ type: "line3D", name: "ATM", data: atm, lineStyle: { width: 4, color: cssVar("text.atm") } }]
        : []),
      ...(dots.length > 0
        ? [{ type: "scatter3D", name: "quotes", data: dots, symbolSize: 4, itemStyle: { color: cssVar("chart.quoteDot") } }]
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
      <div ref={el} role="img" aria-label={p.ariaLabel} tabIndex={0} style={{ height: p.height ?? 360, width: "100%" }} />
      <HiddenTable table={table} caption={p.ariaLabel} />
    </div>
  );
}
