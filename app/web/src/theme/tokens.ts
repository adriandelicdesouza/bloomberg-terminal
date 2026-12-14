// Design tokens: exactly the names and values in docs/spec/frontend/tokens.md.
// tokens.css mirrors them as custom properties; a test checks the two agree.
// Components never use a raw hex value: they use var(--…) via `cssVar`.

export const color = {
  bg: {
    base: "#000000",
    panelHeader: "#FFA028",
    contextBlock: "#FFA028",
    functionBlock: "#C8102E",
    titleBar: "#1E1E1E",
    tableHeader: "#2B2B2B",
    tab: "#2B2B2B",
    tabActive: "#5A5A5A",
    input: "#1E1E1E",
    rowHover: "#1A1A1A",
    unavailable: "#151515",
    extrapolated: "#3A3A3A",
  },
  text: {
    value: "#FFFFFF",
    label: "#FFA028",
    linkHover: "#FFD08A",
    onAmber: "#000000",
    onFunction: "#FFFFFF",
    up: "#2EE85A",
    down: "#FF3B3B",
    message: "#FF5A4E",
    warning: "#FFD23F",
    secondary: "#C8C8C8",
    action: "#9A9A9A",
    muted: "#8C8C8C",
    atm: "#FFE7B0",
  },
  border: {
    divider: "#333333",
    panel: "#2B2B2B",
    input: "#444444",
    focus: "#FFA028",
  },
  chart: {
    s1: "#FFA028",
    s2: "#FFFFFF",
    s3: "#3FA9F5",
    s4: "#FF3B3B",
    s5: "#2EE85A",
    grid: "#333333",
    axis: "#C8C8C8",
    quoteDot: "#FFFFFF",
  },
} as const;

export const font = {
  family: "'Roboto Mono', ui-monospace, 'SFMono-Regular', Menlo, Consolas, monospace",
  weight: { regular: 400, medium: 500, bold: 700 },
  size: { xs: "11px", sm: "12px", md: "13px", lg: "14px", cmd: "15px", xl: "17px" },
  lineHeight: { base: 1.35, tight: 1.2 },
  fontVariantNumeric: "tabular-nums",
} as const;

export const space = {
  0: "0",
  1: "1px",
  2: "2px",
  3: "4px",
  4: "6px",
  5: "8px",
  6: "12px",
  7: "14px",
  8: "16px",
} as const;

/** HEAT tile scale as RGB triples (the theme owns colour; heatLayout interpolates these). */
export const heatRgb = {
  neutral: [42, 42, 42],
  up: [30, 142, 62],
  down: [197, 34, 31],
  unavailable: [60, 60, 60],
} as const;

export const radius = "0";
export const borderWidth = "1px";

export const layout = {
  // No fixed page width: the layout wraps on tablet and phone widths (#603).
  panelGap: "8px",
  functionBlockMinWidth: "220px",
} as const;

export const z = { base: 0, sticky: 10, chartOverlay: 20, menu: 30, banner: 40, toast: 50 } as const;

/** IV colour ramp stops, top (hi) to bottom (lo), from the mockup. */
export const ivRamp = [
  "hsl(0,95%,50%)",
  "hsl(23,95%,48%)",
  "hsl(46,95%,47%)",
  "hsl(69,95%,45%)",
  "hsl(92,95%,44%)",
  "hsl(115,95%,42%)",
] as const;

export type BgToken = `bg.${keyof typeof color.bg}`;
export type TextToken = `text.${keyof typeof color.text}`;
export type ChartToken = `chart.${keyof typeof color.chart}`;
export type BorderToken = `border.${keyof typeof color.border}`;
export type ColorToken = BgToken | TextToken | ChartToken | BorderToken;

/** CSS custom property for a colour token: "text.label" -> "var(--text-label)". */
export function cssVar(token: ColorToken): string {
  const [group, name] = token.split(".") as [string, string];
  return `var(--${group}-${name.replace(/[A-Z]/g, (c) => `-${c.toLowerCase()}`)})`;
}

/** Hex value of a colour token (for charts and tests). */
export function hex(token: ColorToken): string {
  const [group, name] = token.split(".") as [keyof typeof color, string];
  return (color[group] as Record<string, string>)[name] ?? "";
}

// Defaults for the SET colour pickers (kept in the theme so pages hold no raw hex).
export const DEFAULT_HEADER_COLOR = "#FFA028";
export const DEFAULT_TEXT_COLOR = "#E0E0E0";
