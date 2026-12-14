import { PRESET_ACCENTS } from "../../theme/presets";

// Display preferences for SET. Stored in this browser only (localStorage term.prefs). Invalid or missing values fall back to defaults.
export const PREFS_KEY = "term.prefs";

export const TIME_ZONES = ["America/Toronto", "America/New_York", "UTC", "Europe/London", "Europe/Zurich", "Asia/Tokyo"] as const;
export const NUMBER_LOCALES = ["en-US", "en-CA", "en-GB", "de-CH", "fr-CA"] as const;
export const BASE_CURRENCIES = ["CAD", "USD", "EUR", "GBP", "CHF"] as const;
export const REFRESH_SECONDS = [0, 15, 30, 60, 300] as const;
export const THEMES = ["dark", "light"] as const;
export const ACCENT_PRESETS = ["amber", "green", "cyan", "violet", "custom"] as const;
export const DENSITIES = ["compact", "normal", "comfortable"] as const;
export const FONT_SIZES = ["sm", "md", "lg"] as const;
export const PANEL_GAPS = ["tight", "normal", "wide"] as const;
export const PANEL_COLUMNS = ["auto", "1", "2", "3"] as const;

export type AccentPreset = (typeof ACCENT_PRESETS)[number];

export interface ColorOverrides {
  accent?: string;
  bg?: string;
  text?: string;
  up?: string;
  down?: string;
}

export interface LayoutPrefs {
  density: (typeof DENSITIES)[number];
  fontSize: (typeof FONT_SIZES)[number];
  panelGap: (typeof PANEL_GAPS)[number];
  panelColumns: (typeof PANEL_COLUMNS)[number];
}

export interface Prefs {
  timeZone: (typeof TIME_ZONES)[number];
  numberLocale: (typeof NUMBER_LOCALES)[number];
  baseCurrency: (typeof BASE_CURRENCIES)[number];
  /** Seconds between automatic refreshes; 0 = manual only. */
  refreshSeconds: (typeof REFRESH_SECONDS)[number];
  theme: (typeof THEMES)[number];
  headerColor?: string;
  textColor?: string;
  accentPreset: AccentPreset;
  colors: ColorOverrides;
  layout: LayoutPrefs;
}

export const DEFAULT_LAYOUT: LayoutPrefs = {
  density: "normal",
  fontSize: "md",
  panelGap: "normal",
  panelColumns: "auto",
};

export const DEFAULT_PREFS: Prefs = {
  timeZone: "America/Toronto",
  numberLocale: "en-US",
  baseCurrency: "CAD",
  refreshSeconds: 60,
  theme: "dark",
  accentPreset: "amber",
  colors: {},
  layout: { ...DEFAULT_LAYOUT },
};

export { PRESET_ACCENTS };

const HEX_COLOR_RE = /^#[0-9a-fA-F]{6}$/;

function pick<T extends string | number>(allowed: readonly T[], v: unknown, fallback: T): T {
  return allowed.includes(v as T) ? (v as T) : fallback;
}

function pickHex(v: unknown): string | undefined {
  return typeof v === "string" && HEX_COLOR_RE.test(v) ? v.toUpperCase() : undefined;
}

function normalizeColors(raw: unknown): ColorOverrides {
  const r = (typeof raw === "object" && raw !== null ? raw : {}) as Record<string, unknown>;
  const out: ColorOverrides = {};
  const accent = pickHex(r.accent);
  const bg = pickHex(r.bg);
  const text = pickHex(r.text);
  const up = pickHex(r.up);
  const down = pickHex(r.down);
  if (accent) out.accent = accent;
  if (bg) out.bg = bg;
  if (text) out.text = text;
  if (up) out.up = up;
  if (down) out.down = down;
  return out;
}

function normalizeLayout(raw: unknown): LayoutPrefs {
  const r = (typeof raw === "object" && raw !== null ? raw : {}) as Record<string, unknown>;
  return {
    density: pick(DENSITIES, r.density, DEFAULT_LAYOUT.density),
    fontSize: pick(FONT_SIZES, r.fontSize, DEFAULT_LAYOUT.fontSize),
    panelGap: pick(PANEL_GAPS, r.panelGap, DEFAULT_LAYOUT.panelGap),
    panelColumns: pick(PANEL_COLUMNS, r.panelColumns, DEFAULT_LAYOUT.panelColumns),
  };
}

export function normalizePrefs(raw: unknown): Prefs {
  const r = (typeof raw === "object" && raw !== null ? raw : {}) as Record<string, unknown>;
  return {
    timeZone: pick(TIME_ZONES, r.timeZone, DEFAULT_PREFS.timeZone),
    numberLocale: pick(NUMBER_LOCALES, r.numberLocale, DEFAULT_PREFS.numberLocale),
    baseCurrency: pick(BASE_CURRENCIES, r.baseCurrency, DEFAULT_PREFS.baseCurrency),
    refreshSeconds: pick(REFRESH_SECONDS, r.refreshSeconds, DEFAULT_PREFS.refreshSeconds),
    theme: pick(THEMES, r.theme, DEFAULT_PREFS.theme),
    headerColor: typeof r.headerColor === "string" && /^#[0-9a-fA-F]{6}$/.test(r.headerColor) ? r.headerColor : undefined,
    textColor: typeof r.textColor === "string" && /^#[0-9a-fA-F]{6}$/.test(r.textColor) ? r.textColor : undefined,
    accentPreset: pick(ACCENT_PRESETS, r.accentPreset, DEFAULT_PREFS.accentPreset),
    colors: normalizeColors(r.colors),
    layout: normalizeLayout(r.layout),
  };
}

export function loadPrefs(): Prefs {
  try {
    const s = localStorage.getItem(PREFS_KEY);
    return normalizePrefs(s ? JSON.parse(s) : null);
  } catch {
    return DEFAULT_PREFS;
  }
}

/** Returns false when browser storage is unavailable. */
export function savePrefs(p: Prefs): boolean {
  try {
    localStorage.setItem(PREFS_KEY, JSON.stringify(p));
    return true;
  } catch {
    return false;
  }
}

export function applyTheme(theme: Prefs["theme"], headerColor?: string, textColor?: string): void {
  if (typeof document === "undefined") return;
  const root = document.documentElement;
  root.dataset.theme = theme;
  if (headerColor) root.style.setProperty("--bg-context-block", headerColor);
  else root.style.removeProperty("--bg-context-block");
  if (textColor) root.style.setProperty("--text-primary", textColor);
  else root.style.removeProperty("--text-primary");
}

const GAP_PX: Record<LayoutPrefs["panelGap"], string> = {
  tight: "4px",
  normal: "8px",
  wide: "16px",
};

function setOrClearVar(el: HTMLElement, name: string, value: string | undefined): void {
  if (value) el.style.setProperty(name, value);
  else el.style.removeProperty(name);
}

export function applyPrefs(p: Prefs): void {
  if (typeof document === "undefined") return;
  const el = document.documentElement;
  applyTheme(p.theme, p.headerColor, p.textColor);
  el.dataset.density = p.layout.density;
  el.dataset.fontSize = p.layout.fontSize;
  el.dataset.panelColumns = p.layout.panelColumns;
  el.style.setProperty("--layout-panel-gap", GAP_PX[p.layout.panelGap]);

  const accent = p.accentPreset === "custom" ? p.colors.accent : PRESET_ACCENTS[p.accentPreset];
  const isDefaultAmber = p.accentPreset === "amber" && !p.colors.accent;
  const accentVal = isDefaultAmber ? undefined : accent;
  setOrClearVar(el, "--bg-panel-header", accentVal);
  setOrClearVar(el, "--bg-context-block", accentVal);
  setOrClearVar(el, "--text-label", accentVal);
  setOrClearVar(el, "--border-focus", accentVal);
  setOrClearVar(el, "--chart-s1", accentVal);

  setOrClearVar(el, "--bg-base", p.colors.bg);
  setOrClearVar(el, "--text-value", p.colors.text);
  setOrClearVar(el, "--text-up", p.colors.up);
  setOrClearVar(el, "--chart-s5", p.colors.up);
  setOrClearVar(el, "--text-down", p.colors.down);
  setOrClearVar(el, "--chart-s4", p.colors.down);
}
