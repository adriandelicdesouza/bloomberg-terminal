// Chart wrappers (components.md, "Chart wrappers"). Each takes API series as-is.
import { useMemo } from "react";

import { Chart, type ChartApi, type ChartState, type DataTableSpec } from "./Chart";
import {
  candleOption,
  curveOption,
  densityOption,
  heatmapOption,
  histogramOption,
  lineOption,
  sparklineOption,
  volumeOption,
  type VolumeProps,
  type CandleProps,
  type CurveProps,
  type DensityProps,
  type HeatmapProps,
  type HistogramProps,
  type LineProps,
  type SparklineProps,
} from "./options";
import { buildTheme } from "./theme";

interface Common {
  ariaLabel: string;
  height?: number;
  state?: ChartState;
  showData?: boolean;
  onReady?: (api: ChartApi) => void;
}

const theme = buildTheme();

export function lineTable(p: LineProps): DataTableSpec {
  const xs = [...new Set(p.series.flatMap((s) => s.points.map(([x]) => x)))];
  const byName = p.series.map((s) => new Map(s.points));
  return { columns: ["x", ...p.series.map((s) => s.name)], rows: xs.map((x) => [x, ...byName.map((m) => { const v = m.get(x); return v === undefined || v === "" ? "n/a" : p.yFormat(v); })]) };
}

export function LineChart(p: LineProps & Common) {
  const option = useMemo(() => lineOption(p, theme), [p]);
  return <Chart {...p} option={option} table={lineTable(p)} />;
}

export function curveTable(p: CurveProps): DataTableSpec {
  return { columns: ["Curve", "Tenor", "Value"], rows: p.curves.flatMap((c) => c.points.map(([lbl, , v]) => [c.name, lbl, p.yFormat(v)])) };
}

export function Curve(p: CurveProps & Common) {
  const option = useMemo(() => curveOption(p, theme), [p]);
  return <Chart {...p} option={option} table={curveTable(p)} />;
}

export function heatmapTable(p: HeatmapProps): DataTableSpec {
  return { columns: ["", ...p.cols], rows: p.cells.map((row, r) => [p.rows[r] ?? "", ...row.map((v) => ("value" in v ? p.format(v.value) : "n/a"))]) };
}

export function Heatmap(p: HeatmapProps & Common) {
  const option = useMemo(() => heatmapOption(p, theme), [p]);
  return <Chart {...p} option={option} table={heatmapTable(p)} />;
}

export function densityTable(p: DensityProps): DataTableSpec {
  return { columns: ["Value", "Density"], rows: p.points.map(([x, y]) => [p.xFormat(x), y]) };
}

export function Density(p: DensityProps & Common) {
  const option = useMemo(() => densityOption(p, theme), [p]);
  return <Chart {...p} option={option} table={densityTable(p)} />;
}

export function histogramTable(p: HistogramProps): DataTableSpec {
  return { columns: ["From", "To", "Count"], rows: p.bins.map((b) => [p.xFormat(b.lo), p.xFormat(b.hi), b.count]) };
}

export function Histogram(p: HistogramProps & Common) {
  const option = useMemo(() => histogramOption(p, theme), [p]);
  return <Chart {...p} option={option} table={histogramTable(p)} />;
}

export function Sparkline(p: SparklineProps & Common) {
  const option = useMemo(() => sparklineOption(p), [p]);
  return <Chart {...p} height={p.height ?? 20} option={option} table={{ columns: ["x", "y"], rows: p.points.map(([x, y]) => [x, y]) }} />;
}

export function candleTable(p: CandleProps): DataTableSpec {
  return { columns: ["Time", "Open", "High", "Low", "Close"], rows: p.bars.map(([t, o, h, l, c]) => [t, p.yFormat(o), p.yFormat(h), p.yFormat(l), p.yFormat(c)]) };
}

export function CandleChart(p: CandleProps & Common) {
  const option = useMemo(() => candleOption(p, theme), [p]);
  return <Chart {...p} option={option} table={candleTable(p)} />;
}

export function volumeTable(p: VolumeProps): DataTableSpec {
  return { columns: ["Time", "Volume"], rows: p.bars.map(([t, v]) => [t, p.yFormat(v)]) };
}

export function VolumeChart(p: VolumeProps & Common) {
  const option = useMemo(() => volumeOption(p, theme), [p]);
  return <Chart {...p} option={option} table={volumeTable(p)} />;
}
