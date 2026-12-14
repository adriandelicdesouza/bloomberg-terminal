import { color } from "./tokens";

export const PRESET_ACCENTS = {
  amber: color.bg.panelHeader,
  green: color.text.up,
  cyan: color.chart.s3,
  violet: "#B388FF",
} as const;

export const THEME_COLOR_DEFAULTS = {
  dark: {
    bg: color.bg.base,
    text: color.text.value,
    up: color.text.up,
    down: color.text.down,
  },
  light: {
    bg: "#F5F5F2",
    text: "#111111",
    up: "#15803D",
    down: "#B91C1C",
  },
} as const;
