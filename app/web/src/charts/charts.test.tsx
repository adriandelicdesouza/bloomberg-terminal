import { renderToStaticMarkup } from "react-dom/server";
import { describe, expect, it } from "vitest";

import { ok, unavailable } from "../fixtures/sample";
import { pct, price, ratePct } from "../format";
import { color, ivRamp } from "../theme/tokens";
import { readout } from "./Chart";
import { candleOption, curveOption, densityOption, heatmapOption, lineOption, sparklineOption } from "./options";
import { buildTheme } from "./theme";
import { CandleChart, Curve, Density, Heatmap, Histogram, LineChart, Sparkline, lineTable } from "./wrappers";

const theme = buildTheme();
type AnyOpt = Record<string, any>; // eslint-disable-line @typescript-eslint/no-explicit-any

describe("theme mapping uses tokens only", () => {
  it("maps the charts.md table", () => {
    expect(theme.backgroundColor).toBe("transparent");
    expect(theme.color).toEqual([color.chart.s1, color.chart.s2, color.chart.s3, color.chart.s4, color.chart.s5]);
    expect(theme.valueAxis.axisLabel.color).toBe(color.chart.axis);
    expect(theme.valueAxis.axisLabel.fontSize).toBe(10);
    expect(theme.valueAxis.nameTextStyle.color).toBe(color.text.label);
    expect(theme.valueAxis.axisLine.lineStyle.color).toBe(color.border.divider);
    expect(theme.valueAxis.splitLine.lineStyle).toEqual({ color: color.chart.grid, type: [2, 3] });
    expect(theme.tooltip.backgroundColor).toBe(color.bg.base);
    expect(theme.tooltip.borderColor).toBe(color.border.panel);
    expect(theme.tooltip.axisPointer.lineStyle.color).toBe(color.text.secondary);
    expect(theme.animation).toBe(false);
  });
});

const ust = [
  { name: "Today", colourToken: "chart.s1" as const, width: 2, points: [["1M", "0.0833", "4.31"], ["1Y", "1", "4.05"], ["10Y", "10", "4.18"]] as [string, string, string][] },
  { name: "1W ago", colourToken: "chart.s2" as const, style: "dashed" as const, points: [["1M", "0.0833", "4.30"], ["10Y", "10", "4.20"]] as [string, string, string][] },
];

describe("option builders plot API points as given", () => {
  it("line: one data item per API point, raw string kept for the readout", () => {
    const o: AnyOpt = lineOption({ xType: "time", yFormat: ratePct, zoom: true, series: [{ name: "IV30", colourToken: "chart.s1", points: [["2026-12-01", "23.6"], ["2026-12-02", "24.1"]] }] }, theme);
    expect(o.series[0].data).toEqual([["2026-12-01", 23.6, "23.6"], ["2026-12-02", 24.1, "24.1"]]);
    expect(o.series[0].lineStyle.color).toBe(color.chart.s1);
    expect(o.dataZoom[0].type).toBe("inside");
    expect(o.animation).toBe(false);
    const tip = o.tooltip.formatter([{ seriesName: "IV30", data: ["2026-12-01", 23.6, "23.6"] }]);
    expect(tip).toBe("2026-12-01<br/>IV30 23.60%");
  });
  it("curve: sqrt tenor axis with ticks at the API tenors", () => {
    const o: AnyOpt = curveOption({ curves: ust, yFormat: ratePct }, theme);
    expect(o.series[0].data[2]).toEqual([Math.sqrt(10), 4.18, "4.18", "10Y"]);
    expect(o.xAxis.axisLabel.customValues).toEqual([Math.sqrt(0.0833), 1, Math.sqrt(10)]);
    expect(o.xAxis.axisLabel.formatter(1)).toBe("1Y");
    expect(o.series[1].lineStyle.type).toEqual([4, 3]);
  });
  it("heatmap: ramp from token stops, n/a cells kept, bounds from the API", () => {
    const o: AnyOpt = heatmapOption({ rows: ["1M", "3M"], cols: ["90%", "100%"], cells: [[ok("25.1"), ok("23.9")], [unavailable(), ok("22.0")]], legend: { min: "20", max: "50" }, format: (s) => pct(s, "iv") }, theme);
    expect(o.visualMap.min).toBe(20);
    expect(o.visualMap.inRange.color).toEqual([...ivRamp].reverse());
    expect(o.series[0].data).toContainEqual([0, 1, null, "n/a"]);
    expect(o.series[0].label.formatter({ data: [1, 0, 23.9, "23.9"] })).toBe("23.9%");
  });
  it("density, sparkline, candles", () => {
    const d: AnyOpt = densityOption({ points: [["100", "0.01"], ["110", "0.02"]], band: { lo: "100", hi: "110" }, markers: [{ label: "Price", value: "105" }], xFormat: price }, theme);
    expect(d.series[0].markArea.data[0][0].xAxis).toBe(100);
    expect(d.series[0].markLine.data[0].name).toBe("Price");
    const s: AnyOpt = sparklineOption({ points: [["a", "1"], ["b", "2"]] });
    expect(s.series[0].data).toEqual([1, 2]);
    const c: AnyOpt = candleOption({ bars: [["t1", "1.08", "1.09", "1.07", "1.085"]], yFormat: price }, theme);
    expect(c.series[0].data[0]).toEqual([1.08, 1.085, 1.07, 1.09]); // open, close, low, high
    expect(c.series[0].itemStyle.color).toBe(color.chart.s5);
    expect(c.series[0].itemStyle.color0).toBe(color.chart.s4);
  });
});

describe("hidden data table and states", () => {
  it("line table fills gaps with n/a, readout names each column", () => {
    const t = lineTable({ xType: "category", yFormat: ratePct, series: [{ name: "A", colourToken: "chart.s1", points: [["x1", "1"], ["x2", "2"]] }, { name: "B", colourToken: "chart.s3", points: [["x2", "3"]] }] });
    expect(t.rows).toEqual([["x1", "1.00%", "n/a"], ["x2", "2.00%", "3.00%"]]);
    expect(readout(t, 1)).toBe("x x2, A 2.00%, B 3.00%");
  });
  const un = { kind: "unavailable", reason: "No chain snapshot stored yet", source: "SAMPLE DATA" } as const;
  it.each([
    ["LineChart", <LineChart key="l" ariaLabel="IV vs HV" state={un} xType="time" yFormat={ratePct} series={[{ name: "IV30", colourToken: "chart.s1", points: [["2026-12-01", "23.6"]] }]} />],
    ["Curve", <Curve key="c" ariaLabel="UST curve" state={un} curves={ust} yFormat={ratePct} />],
    ["Heatmap", <Heatmap key="h" ariaLabel="Vol table" state={un} rows={["1M"]} cols={["100%"]} cells={[[ok("23.9")]]} legend={{ min: "20", max: "50" }} format={(s) => pct(s, "iv")} />],
    ["Density", <Density key="d" ariaLabel="Belief" state={un} points={[["100", "0.1"]]} xFormat={price} />],
    ["Histogram", <Histogram key="g" ariaLabel="Bins" state={un} bins={[{ lo: "1", hi: "2", count: "3" }]} xFormat={price} />],
    ["Sparkline", <Sparkline key="s" ariaLabel="Spark" state={un} points={[["a", "1"]]} />],
    ["CandleChart", <CandleChart key="k" ariaLabel="EURUSD" state={un} bars={[["t", "1", "2", "0.5", "1.5"]]} yFormat={price} />],
  ])("%s renders unavailable with the reason and its data table", (_, el) => {
    const html = renderToStaticMarkup(el);
    expect(html).toContain("No chain snapshot stored yet");
    expect(html).toContain('class="sr-only"');
    expect(html).toContain("<table");
  });
  it("default renders role=img with an aria label and focusable", () => {
    const html = renderToStaticMarkup(<Curve ariaLabel="UST curve" curves={ust} yFormat={ratePct} />);
    expect(html).toContain('role="img"');
    expect(html).toContain('aria-label="UST curve"');
    expect(html).toContain('tabindex="0"');
    expect(html).toContain("4.18%");
  });
  it("empty shows its message over the axes", () => {
    expect(renderToStaticMarkup(<Curve ariaLabel="UST" state={{ kind: "empty", message: "No curve stored for 2026-12-05" }} curves={[]} yFormat={ratePct} />)).toContain("No curve stored for 2026-12-05");
  });
});
