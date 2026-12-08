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

export function surfaceOption(p: Surface3DProps) {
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
