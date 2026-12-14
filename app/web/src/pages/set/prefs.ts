// Display preferences for SET. Stored in this browser only (localStorage term.prefs). Invalid or missing values fall back to defaults.
export const PREFS_KEY = "term.prefs";

export const TIME_ZONES = ["America/Toronto", "America/New_York", "UTC", "Europe/London", "Europe/Zurich", "Asia/Tokyo"] as const;
export const NUMBER_LOCALES = ["en-US", "en-CA", "en-GB", "de-CH", "fr-CA"] as const;
export const BASE_CURRENCIES = ["CAD", "USD", "EUR", "GBP", "CHF"] as const;
export const REFRESH_SECONDS = [0, 15, 30, 60, 300] as const;
export const THEMES = ["dark", "light"] as const;

export interface Prefs {
  timeZone: (typeof TIME_ZONES)[number];
  numberLocale: (typeof NUMBER_LOCALES)[number];
  baseCurrency: (typeof BASE_CURRENCIES)[number];
  /** Seconds between automatic refreshes; 0 = manual only. */
  refreshSeconds: (typeof REFRESH_SECONDS)[number];
  theme: (typeof THEMES)[number];
  headerColor?: string;
  textColor?: string;
}

export const DEFAULT_PREFS: Prefs = { timeZone: "America/Toronto", numberLocale: "en-US", baseCurrency: "CAD", refreshSeconds: 60, theme: "dark" };

function pick<T extends string | number>(allowed: readonly T[], v: unknown, fallback: T): T {
  return allowed.includes(v as T) ? (v as T) : fallback;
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
