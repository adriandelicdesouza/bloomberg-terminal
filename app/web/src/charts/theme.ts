// ECharts theme from tokens only (charts.md, "Theme").
import { color, font, type ChartToken } from "../theme/tokens";

export const SERIES_ORDER: ChartToken[] = ["chart.s1", "chart.s2", "chart.s3", "chart.s4", "chart.s5"];
export const DASH: Record<"solid" | "dashed" | "dotted", number[] | "solid"> = {
  solid: "solid",
  dashed: [4, 3],
  dotted: [1, 2],
};

const axis = {
  axisLine: { lineStyle: { color: color.border.divider } },
  axisTick: { lineStyle: { color: color.border.divider } },
  axisLabel: { color: color.chart.axis, fontFamily: font.family, fontSize: 10 },
  nameTextStyle: { color: color.text.label, fontSize: 11, fontFamily: font.family },
  splitLine: { lineStyle: { color: color.chart.grid, type: [2, 3] } },
};

export function buildTheme() {
  return {
    backgroundColor: "transparent",
    color: [color.chart.s1, color.chart.s2, color.chart.s3, color.chart.s4, color.chart.s5],
    textStyle: { color: color.chart.axis, fontFamily: font.family, fontSize: 10 },
    animation: false,
    categoryAxis: axis,
    valueAxis: axis,
    timeAxis: axis,
    logAxis: axis,
    tooltip: {
      backgroundColor: color.bg.base,
      borderColor: color.border.panel,
      borderWidth: 1,
      borderRadius: 0,
      extraCssText: "box-shadow:none;border-radius:0;",
      textStyle: { color: color.text.value, fontSize: 12, fontFamily: font.family },
      axisPointer: { lineStyle: { color: color.text.secondary, width: 1, type: "dashed" }, crossStyle: { color: color.text.secondary } },
    },
    legend: { bottom: 0, left: 0, textStyle: { color: color.chart.axis, fontSize: 11, fontFamily: font.family } },
  };
}

export type Theme = ReturnType<typeof buildTheme>;
