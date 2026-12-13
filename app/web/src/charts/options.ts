// Pure builders: props -> ECharts option. Points are plotted as the API gave them. Decimal strings
// become numbers only for plot positions (num()); every readout uses the page formatter on the
// original string. Nothing is derived or interpolated here.
import type { Val } from "../api/val";
import { color, ivRamp, type ChartToken } from "../theme/tokens";
import { DASH, type Theme } from "./theme";

export type LineStyleName = keyof typeof DASH;
export type Fmt = (s: string) => string;

/** Plot position for an API decimal string. Never shown, never used for maths. */
export function num(s: string): number {
  return Number(s);
}

const hexOf = (t: ChartToken) => color.chart[t.slice(6) as keyof typeof color.chart];

export interface LineSeries {
  name: string;
  points: [string, string][]; // [x (ISO date or category), y decimal string]
  style?: LineStyleName;
  colourToken: ChartToken;
  width?: number;
  /** Quote dots only: no line, one symbol per point. */
  dots?: boolean;
  /** Which y axis the series reads. Secondary is drawn on the right (for example Delta beside Price). */
  axis?: "primary" | "secondary";
}

export interface LineProps {
  series: LineSeries[];
  /** "value": numeric x (for example moneyness), each point at its own position. */
  xType: "time" | "category" | "value";
  yFormat: Fmt;
  yName?: string;
  /** Right-hand axis name, used only when a series sits on the secondary axis. */
  yNameSecondary?: string;
  zoom?: boolean;
  /** Time axes only: extend the x axis to this ISO date (for example the forecast horizon). */
  xMax?: string;
}

function tooltip(theme: Theme, yFormat: Fmt) {
  return {
    ...theme.tooltip,
    trigger: "axis",
    formatter: (params: { seriesName: string; data: unknown[] }[]) => {
      const first = params[0];
      if (!first) return "";
      const head = String(first.data[0]);
      const lines = params.map((p) => `${p.seriesName} ${yFormat(String(p.data[p.data.length - 1]))}`);
      return [head, ...lines].join("<br/>");
    },
  };
}

function lineSeries(s: LineSeries, xType: LineProps["xType"], yAxisIndex: number) {
  return {
    type: "line",
    name: s.name,
    yAxisIndex,
    showSymbol: s.dots === true,
    symbolSize: s.dots ? 5 : 4,
    // [x, plotY, rawY]: the raw string feeds the readout.
    data: s.points.map(([x, y]) => [xType === "value" ? num(x) : x, num(y), y]),
    encode: { x: 0, y: 1 },
    lineStyle: s.dots
      ? { width: 0, opacity: 0 }
      : { color: hexOf(s.colourToken), width: s.width ?? 1, type: DASH[s.style ?? "solid"] },
    itemStyle: { color: hexOf(s.colourToken) },
  };
}

export function lineOption(p: LineProps, theme: Theme) {
  const hasSecondary = p.series.some((s) => s.axis === "secondary");
  return {
    animation: false,
    grid: { left: 48, right: 16, top: 16, bottom: p.series.length > 1 ? 40 : 24 },
    xAxis: {
      type: p.xType,
      ...theme.timeAxis,
      ...(p.xType === "value" ? { scale: true } : {}),
      axisPointer: { show: true },
      ...(p.xType === "time" && p.xMax ? { max: Date.parse(p.xMax) } : {}),
    },
    yAxis: hasSecondary
      ? [
          { type: "value", scale: true, name: p.yName, ...theme.valueAxis, axisLabel: { ...theme.valueAxis.axisLabel } },
          { type: "value", scale: true, name: p.yNameSecondary, position: "right", ...theme.valueAxis, splitLine: { show: false }, axisLabel: { ...theme.valueAxis.axisLabel } },
        ]
      : { type: "value", scale: true, name: p.yName, ...theme.valueAxis, axisLabel: { ...theme.valueAxis.axisLabel } },
    tooltip: tooltip(theme, p.yFormat),
    legend: p.series.length > 1 ? { ...theme.legend, data: p.series.map((s) => s.name) } : undefined,
    dataZoom: p.zoom && p.xType === "time" ? [{ type: "inside", xAxisIndex: 0 }] : undefined,
    series: p.series.map((s) => lineSeries(s, p.xType, hasSecondary && s.axis === "secondary" ? 1 : 0)),
  };
}

export interface CurveSeries {
  name: string;
  points: [string, string, string][]; // [tenor label, years, value]
  style?: LineStyleName;
  colourToken: ChartToken;
  width?: number;
}

export interface CurveProps {
  curves: CurveSeries[];
  yFormat: Fmt;
  yName?: string;
}

/** Tenor axis is sqrt-scaled years; ticks sit at the curve's own tenors with their labels. */
export function curveOption(p: CurveProps, theme: Theme) {
  const ticks = new Map<number, string>();
  for (const c of p.curves) for (const [lbl, yrs] of c.points) ticks.set(Math.sqrt(num(yrs)), lbl);
  const positions = [...ticks.keys()].sort((a, b) => a - b);
  return {
    animation: false,
    grid: { left: 48, right: 16, top: 16, bottom: p.curves.length > 1 ? 40 : 24 },
    xAxis: {
      type: "value",
      min: positions[0],
      max: positions[positions.length - 1],
      ...theme.valueAxis,
      axisTick: { ...theme.valueAxis.axisTick, customValues: positions },
      axisLabel: { ...theme.valueAxis.axisLabel, customValues: positions, formatter: (v: number) => ticks.get(v) ?? "" },
      splitLine: { show: false },
    },
    yAxis: { type: "value", scale: true, name: p.yName, ...theme.valueAxis },
    tooltip: {
      ...theme.tooltip,
      trigger: "axis",
      axisPointer: { type: "cross", lineStyle: theme.tooltip.axisPointer.lineStyle },
      formatter: (params: { seriesName: string; data: unknown[] }[]) =>
        params.map((q) => `${String(q.data[3])} ${q.seriesName} ${p.yFormat(String(q.data[2]))}`).join("<br/>"),
    },
    legend: p.curves.length > 1 ? { ...theme.legend, data: p.curves.map((c) => c.name) } : undefined,
    series: p.curves.map((c) => ({
      type: "line",
      name: c.name,
      showSymbol: true,
      symbolSize: 3,
      data: c.points.map(([lbl, yrs, v]) => [Math.sqrt(num(yrs)), num(v), v, lbl]),
      lineStyle: { color: hexOf(c.colourToken), width: c.width ?? 1, type: DASH[c.style ?? "solid"] },
      itemStyle: { color: hexOf(c.colourToken) },
    })),
  };
}

export interface HeatmapProps {
  rows: string[];
  cols: string[];
  cells: Val<string>[][]; // [row][col]
  legend: { min: string; max: string };
  format: Fmt;
}

/** IV ramp: colours come from the token stops; the API gives the bounds. */
export function heatmapOption(p: HeatmapProps, theme: Theme) {
  const data: [number, number, number | null, string][] = [];
  p.cells.forEach((row, r) =>
    row.forEach((v, c) => data.push([c, r, "value" in v ? num(v.value) : null, "value" in v ? v.value : "n/a"])),
  );
  return {
    animation: false,
    grid: { left: 56, right: 16, top: 8, bottom: 24 },
    xAxis: { type: "category", data: p.cols, ...theme.categoryAxis, splitLine: { show: false } },
    yAxis: { type: "category", data: p.rows, ...theme.categoryAxis, splitLine: { show: false } },
    visualMap: {
      show: false,
      min: num(p.legend.min),
      max: num(p.legend.max),
      dimension: 2,
      inRange: { color: [...ivRamp].reverse() },
      outOfRange: { color: color.bg.unavailable },
    },
    tooltip: {
      ...theme.tooltip,
      trigger: "item",
      formatter: (q: { data: [number, number, number | null, string] }) =>
        `${p.rows[q.data[1]] ?? ""} ${p.cols[q.data[0]] ?? ""} ${q.data[3] === "n/a" ? "n/a" : p.format(q.data[3])}`,
    },
    series: [
      {
        type: "heatmap",
        data,
        label: { show: true, color: color.text.value, fontSize: 10, formatter: (q: { data: unknown[] }) => (q.data[3] === "n/a" ? "n/a" : p.format(String(q.data[3]))) },
      },
    ],
  };
}

export interface Marker {
  label: string;
  value: string;
  colourToken?: ChartToken;
}

export interface DensityProps {
  points: [string, string][]; // [x, density]
  markers?: Marker[];
  band?: { lo: string; hi: string }; // e.g. 10-90% from the API
  xFormat: Fmt;
}

export function densityOption(p: DensityProps, theme: Theme) {
  return {
    animation: false,
    grid: { left: 48, right: 16, top: 16, bottom: 24 },
    xAxis: { type: "value", scale: true, ...theme.valueAxis, axisLabel: { ...theme.valueAxis.axisLabel, formatter: (v: number) => p.xFormat(String(v)) } },
    yAxis: { type: "value", ...theme.valueAxis, axisLabel: { show: false } },
    tooltip: {
      ...theme.tooltip,
      trigger: "axis",
      formatter: (params: { data: unknown[] }[]) => (params[0] ? p.xFormat(String(params[0].data[2])) : ""),
    },
    series: [
      {
        type: "line",
        name: "Density",
        showSymbol: false,
        data: p.points.map(([x, y]) => [num(x), num(y), x]),
        lineStyle: { color: color.chart.s1, width: 1.5 },
        itemStyle: { color: color.chart.s1 },
        markArea: p.band ? { silent: true, itemStyle: { color: "rgba(255,160,40,0.15)" }, data: [[{ xAxis: num(p.band.lo) }, { xAxis: num(p.band.hi) }]] } : undefined,
        markLine: p.markers?.length
          ? {
              silent: true,
              symbol: "none",
              label: { color: color.text.value, formatter: (q: { name: string }) => q.name },
              data: p.markers.map((m) => ({ name: m.label, xAxis: num(m.value), lineStyle: { color: hexOf(m.colourToken ?? "chart.s2"), type: "solid" } })),
            }
          : undefined,
      },
    ],
  };
}

export interface HistogramProps {
  bins: { lo: string; hi: string; count: string }[];
  markers?: Marker[];
  xFormat: Fmt;
}

export function histogramOption(p: HistogramProps, theme: Theme) {
  return {
    animation: false,
    grid: { left: 48, right: 16, top: 16, bottom: 24 },
    xAxis: { type: "category", data: p.bins.map((b) => `${p.xFormat(b.lo)}–${p.xFormat(b.hi)}`), ...theme.categoryAxis },
    yAxis: { type: "value", ...theme.valueAxis },
    tooltip: { ...theme.tooltip, trigger: "axis" },
    series: [{ type: "bar", data: p.bins.map((b) => [`${p.xFormat(b.lo)}–${p.xFormat(b.hi)}`, num(b.count), b.count]), itemStyle: { color: color.chart.s1 }, barCategoryGap: "5%" }],
  };
}

export interface SparklineProps {
  points: [string, string][];
  colourToken?: ChartToken;
}

export function sparklineOption(p: SparklineProps) {
  const c = hexOf(p.colourToken ?? "chart.s2");
  return {
    animation: false,
    grid: { left: 0, right: 0, top: 1, bottom: 1 },
    xAxis: { type: "category", show: false, data: p.points.map(([x]) => x) },
    yAxis: { type: "value", show: false, scale: true },
    series: [{ type: "line", showSymbol: false, data: p.points.map(([, y]) => num(y)), lineStyle: { color: c, width: 1 } }],
  };
}

export interface CandleProps {
  bars: [string, string, string, string, string][]; // [t, o, h, l, c]
  overlays?: LineSeries[];
  yFormat: Fmt;
}

export function candleOption(p: CandleProps, theme: Theme) {
  const x = p.bars.map((b) => b[0]);
  return {
    animation: false,
    grid: { left: 56, right: 16, top: 16, bottom: 24 },
    xAxis: { type: "category", data: x, ...theme.categoryAxis, axisPointer: { show: true } },
    yAxis: { type: "value", scale: true, ...theme.valueAxis },
    dataZoom: [{ type: "inside", xAxisIndex: 0 }],
    tooltip: {
      ...theme.tooltip,
      trigger: "axis",
      formatter: (params: { dataIndex: number }[]) => {
        const b = p.bars[params[0]?.dataIndex ?? -1];
        return b ? `${b[0]}<br/>O ${p.yFormat(b[1])} H ${p.yFormat(b[2])} L ${p.yFormat(b[3])} C ${p.yFormat(b[4])}` : "";
      },
    },
    series: [
      {
        type: "candlestick",
        name: "Price",
        // ECharts candlestick order: open, close, low, high.
        data: p.bars.map(([, o, h, l, c]) => [num(o), num(c), num(l), num(h)]),
        itemStyle: { color: color.chart.s5, color0: color.chart.s4, borderColor: color.chart.s5, borderColor0: color.chart.s4 },
      },
      ...(p.overlays ?? []).map((s) => ({ ...lineSeries(s, "category", 0), data: s.points.map(([, y]) => (y === "" ? null : num(y))) })),
    ],
  };
}

export interface VolumeProps {
  bars: [string, string][]; // [t, volume] as the API sends them; charted only, never summed or averaged here
  yFormat: Fmt;
}

/** Volume bars on their own axis (GP "Show volume", SEC-GP in SEC.md). */
export function volumeOption(p: VolumeProps, theme: Theme) {
  return {
    animation: false,
    grid: { left: 56, right: 16, top: 8, bottom: 24 },
    xAxis: { type: "category", data: p.bars.map((b) => b[0]), ...theme.categoryAxis },
    yAxis: { type: "value", ...theme.valueAxis },
    tooltip: {
      ...theme.tooltip,
      trigger: "axis",
      formatter: (params: { dataIndex: number }[]) => {
        const b = p.bars[params[0]?.dataIndex ?? -1];
        return b ? `${b[0]}<br/>Volume ${p.yFormat(b[1])}` : "";
      },
    },
    series: [{ type: "bar", name: "Volume", data: p.bars.map(([, v]) => num(v)), itemStyle: { color: color.chart.s1 }, barCategoryGap: "30%" }],
  };
}
