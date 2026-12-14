// SET / 96: Settings (docs/spec/frontend/pages/SET.md). Token lives in this browser only (localStorage
// term.token). The token is never rendered after saving: only "Token: set" or "Token: not set".
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { Health, WhoAmI } from "../../api/schema.gen";
import { getJson, TOKEN_KEY } from "../../api/client";
import { NumberedRow, Panel } from "../../design";
import { THEME_COLOR_DEFAULTS } from "../../theme/presets";
import { cssVar, DEFAULT_HEADER_COLOR, DEFAULT_TEXT_COLOR } from "../../theme/tokens";
import {
  ACCENT_PRESETS,
  applyPrefs,
  BASE_CURRENCIES,
  DEFAULT_LAYOUT,
  DENSITIES,
  FONT_SIZES,
  loadPrefs,
  NUMBER_LOCALES,
  PANEL_COLUMNS,
  PANEL_GAPS,
  PRESET_ACCENTS,
  REFRESH_SECONDS,
  savePrefs,
  THEMES,
  TIME_ZONES,
  type ColorOverrides,
  type LayoutPrefs,
  type Prefs,
} from "./prefs";

declare const __BUILD_SHA__: string;
declare const __BUILD_TIME__: string;

export function readToken(): boolean {
  try {
    return localStorage.getItem(TOKEN_KEY) !== null;
  } catch {
    return false;
  }
}

export function SetPage() {
  const [tokenSet, setTokenSet] = useState<boolean>(() => readToken());
  const [draft, setDraft] = useState("");
  const [message, setMessage] = useState<string>("");

  const who = useQuery({
    queryKey: ["whoami"],
    queryFn: async () => {
      const res = await fetch("/api/auth/whoami", { headers: { Accept: "application/json" } });
      if (!res.ok) return { status: "unavailable" as const, reason: `HTTP ${res.status}` };
      return { status: "ok" as const, value: (await res.json()) as WhoAmI };
    },
  });
  const health = useQuery({
    queryKey: ["health"],
    queryFn: async () => {
      try {
        return { status: "ok" as const, value: await getJson<Health>("/api/health") };
      } catch {
        return { status: "unavailable" as const, reason: "API unreachable" };
      }
    },
  });

  const save = async () => {
    const token = draft.trim();
    if (!token) return setMessage("Enter a token first");
    try {
      localStorage.setItem(TOKEN_KEY, token);
    } catch {
      return setMessage("Browser storage is unavailable");
    }
    setDraft("");
    setTokenSet(true);
    try {
      const res = await fetch("/api/auth/check", { method: "POST", headers: { "X-Terminal-Token": token } });
      setMessage(res.status === 204 ? "Token accepted" : res.status === 401 ? "Token rejected" : `Check failed: HTTP ${res.status}`);
    } catch {
      setMessage("Check failed: API unreachable");
    }
  };

  const clear = () => {
    try {
      localStorage.removeItem(TOKEN_KEY);
    } catch {
      /* nothing stored */
    }
    setTokenSet(false);
    setMessage("Token cleared");
  };

  const [prefs, setPrefs] = useState<Prefs>(() => loadPrefs());
  const update = (patch: Partial<Prefs>) => {
    const next = { ...prefs, ...patch };
    setPrefs(next);
    applyPrefs(next);
    setMessage(savePrefs(next) ? "Preferences saved" : "Browser storage is unavailable");
  };
  const updateColors = (patch: Partial<ColorOverrides>) => {
    update({ colors: { ...prefs.colors, ...patch } });
  };
  const updateLayout = (patch: Partial<LayoutPrefs>) => {
    update({ layout: { ...prefs.layout, ...patch } });
  };
  const resetColors = () => {
    update({ accentPreset: "amber", colors: {} });
  };
  const resetLayout = () => {
    update({ layout: { ...DEFAULT_LAYOUT } });
  };
  const activeAccent =
    prefs.accentPreset === "custom" ? (prefs.colors.accent ?? PRESET_ACCENTS.amber) : PRESET_ACCENTS[prefs.accentPreset];
  const colorPicker = (label: string, field: number, value: string, onChange: (hex: string) => void) => (
    <span style={{ display: "inline-flex", alignItems: "center", gap: "6px" }}>
      <input
        type="color"
        data-field={field}
        aria-label={label}
        value={value}
        onChange={(e) => onChange(e.target.value.toUpperCase())}
        style={{ background: cssVar("bg.input"), border: `1px solid ${cssVar("border.input")}`, width: "28px", height: "20px", padding: 0, cursor: "pointer" }}
      />
      <span style={{ color: cssVar("text.secondary") }}>{value}</span>
    </span>
  );
  const select = <T extends string>(label: string, field: number, value: T, options: readonly T[], onChange: (v: T) => void, text: (v: T) => string = (v) => v) => (
    <select
      data-field={field}
      aria-label={label}
      value={value}
      onChange={(e) => onChange(e.target.value as T)}
      style={{ background: cssVar("bg.input"), color: cssVar("text.value"), border: 0, font: "inherit", padding: "1px 4px" }}
    >
      {options.map((o) => (
        <option key={o} value={o}>
          {text(o)}
        </option>
      ))}
    </select>
  );

  const access =
    who.data === undefined
      ? "loading"
      : who.data.status === "unavailable"
        ? `unavailable (${who.data.reason})`
        : who.data.value.access === "lan"
          ? "LAN (no token needed)"
          : "tunnel (token needed for changes)";

  const apiVersion = health.data === undefined ? "loading" : health.data.status === "ok" ? health.data.value.version : `unavailable (${health.data.reason})`;
  const engineVersion = health.data === undefined ? "loading" : health.data.status === "ok" ? health.data.value.engine_version : `unavailable (${health.data.reason})`;

  const containerStyle: React.CSSProperties =
    prefs.layout.panelColumns === "auto"
      ? { display: "flex", gap: "var(--layout-panel-gap, 8px)", flexWrap: "wrap", padding: "8px" }
      : { display: "grid", gridTemplateColumns: `repeat(${prefs.layout.panelColumns}, minmax(0, 1fr))`, gap: "var(--layout-panel-gap, 8px)", padding: "8px" };

  return (
    <div style={containerStyle}>
      <Panel title="Write Access ▾">
        <table>
          <tbody>
            <NumberedRow n={11} label="Token">
              <td>
                <input
                  type="password"
                  data-field="11"
                  aria-label="Write token"
                  autoComplete="off"
                  value={draft}
                  onChange={(e) => setDraft(e.target.value)}
                  onKeyDown={(e) => {
                    if (e.key === "Enter") void save();
                  }}
                  style={{ background: cssVar("bg.input"), color: cssVar("text.value"), border: 0, font: "inherit", padding: "1px 4px" }}
                />{" "}
                <button type="button" data-field="12" data-cmd="12" onClick={() => void save()}>
                  12) Save
                </button>{" "}
                <button type="button" data-field="13" data-cmd="13" onClick={clear}>
                  13) Clear
                </button>
              </td>
            </NumberedRow>
            <tr>
              <td colSpan={2} style={{ padding: "2px 8px" }}>
                Token: {tokenSet ? "set" : "not set"} · Access: {access}
              </td>
            </tr>
            <tr>
              <td colSpan={2} role="status" style={{ padding: "2px 8px", color: cssVar("text.message") }}>
                {message}
              </td>
            </tr>
          </tbody>
        </table>
      </Panel>
      <Panel title="Display ▾">
        <table>
          <tbody>
            <NumberedRow n={21} label="Time zone">
              <td>{select("Time zone", 21, prefs.timeZone, TIME_ZONES, (v) => update({ timeZone: v }))}</td>
            </NumberedRow>
            <NumberedRow n={22} label="Number locale">
              <td>{select("Number locale", 22, prefs.numberLocale, NUMBER_LOCALES, (v) => update({ numberLocale: v }))}</td>
            </NumberedRow>
            <NumberedRow n={23} label="Base currency">
              <td>{select("Base currency", 23, prefs.baseCurrency, BASE_CURRENCIES, (v) => update({ baseCurrency: v }))}</td>
            </NumberedRow>
            <NumberedRow n={24} label="Refresh rate">
              <td>
                {select("Refresh rate", 24, String(prefs.refreshSeconds), REFRESH_SECONDS.map(String), (v) => update({ refreshSeconds: REFRESH_SECONDS.find((n) => String(n) === v) ?? 60 }), (v) =>
                  v === "0" ? "Manual" : `${v} s`,
                )}
              </td>
            </NumberedRow>
            <NumberedRow n={25} label="Theme">
              <td>{select("Theme", 25, prefs.theme, THEMES, (v) => update({ theme: v }))}</td>
            </NumberedRow>
            <NumberedRow n={26} label="Header colour">
              <td>
                <input
                  type="color"
                  aria-label="Header colour"
                  value={prefs.headerColor || DEFAULT_HEADER_COLOR}
                  onChange={(e) => update({ headerColor: e.target.value })}
                />
              </td>
            </NumberedRow>
            <NumberedRow n={27} label="Text colour">
              <td>
                <input
                  type="color"
                  aria-label="Text colour"
                  value={prefs.textColor || DEFAULT_TEXT_COLOR}
                  onChange={(e) => update({ textColor: e.target.value })}
                />
              </td>
            </NumberedRow>
            <NumberedRow n={28} label="Reset colours">
              <td>
                <button type="button" onClick={() => update({ headerColor: undefined, textColor: undefined })}>
                  Reset
                </button>
              </td>
            </NumberedRow>
          </tbody>
        </table>
      </Panel>
      <Panel title="Color Customization ▾">
        <table>
          <tbody>
            <NumberedRow n={41} label="Accent preset">
              <td>
                {select(
                  "Accent preset",
                  41,
                  prefs.accentPreset,
                  ACCENT_PRESETS,
                  (v) => update({ accentPreset: v, colors: v === "custom" ? prefs.colors : { ...prefs.colors, accent: undefined } }),
                  (v) => ({ amber: "Amber (default)", green: "Terminal Green", cyan: "Ice Cyan", violet: "Violet", custom: "Custom" })[v],
                )}
              </td>
            </NumberedRow>
            <NumberedRow n={42} label="Accent">
              <td>
                {colorPicker("Accent color", 42, activeAccent, (hex) =>
                  update({ accentPreset: "custom", colors: { ...prefs.colors, accent: hex } }),
                )}
              </td>
            </NumberedRow>
            <NumberedRow n={43} label="Background">
              <td>
                {colorPicker("Background color", 43, prefs.colors.bg ?? THEME_COLOR_DEFAULTS[prefs.theme].bg, (hex) =>
                  updateColors({ bg: hex }),
                )}
              </td>
            </NumberedRow>
            <NumberedRow n={44} label="Text">
              <td>
                {colorPicker("Text color", 44, prefs.colors.text ?? THEME_COLOR_DEFAULTS[prefs.theme].text, (hex) =>
                  updateColors({ text: hex }),
                )}
              </td>
            </NumberedRow>
            <NumberedRow n={45} label="Up / Down">
              <td>
                <span style={{ display: "inline-flex", alignItems: "center", gap: "8px", flexWrap: "wrap" }}>
                  {colorPicker("Up color", 45, prefs.colors.up ?? THEME_COLOR_DEFAULTS[prefs.theme].up, (hex) =>
                    updateColors({ up: hex }),
                  )}
                  {colorPicker("Down color", 46, prefs.colors.down ?? THEME_COLOR_DEFAULTS[prefs.theme].down, (hex) =>
                    updateColors({ down: hex }),
                  )}
                </span>
              </td>
            </NumberedRow>
            <tr>
              <td colSpan={2} style={{ padding: "4px 8px" }}>
                <button type="button" data-field="47" data-cmd="47" onClick={resetColors}>
                  47) Reset colors
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </Panel>
      <Panel title="Layout Customization ▾">
        <table>
          <tbody>
            <NumberedRow n={51} label="Density">
              <td>
                {select(
                  "Density",
                  51,
                  prefs.layout.density,
                  DENSITIES,
                  (v) => updateLayout({ density: v }),
                  (v) => ({ compact: "Compact", normal: "Normal", comfortable: "Comfortable" })[v],
                )}
              </td>
            </NumberedRow>
            <NumberedRow n={52} label="Font size">
              <td>
                {select(
                  "Font size",
                  52,
                  prefs.layout.fontSize,
                  FONT_SIZES,
                  (v) => updateLayout({ fontSize: v }),
                  (v) => ({ sm: "Small (12px)", md: "Medium (13px)", lg: "Large (14px)" })[v],
                )}
              </td>
            </NumberedRow>
            <NumberedRow n={53} label="Panel gap">
              <td>
                {select(
                  "Panel gap",
                  53,
                  prefs.layout.panelGap,
                  PANEL_GAPS,
                  (v) => updateLayout({ panelGap: v }),
                  (v) => ({ tight: "Tight (4px)", normal: "Normal (8px)", wide: "Wide (16px)" })[v],
                )}
              </td>
            </NumberedRow>
            <NumberedRow n={54} label="Panel columns">
              <td>
                {select(
                  "Panel columns",
                  54,
                  prefs.layout.panelColumns,
                  PANEL_COLUMNS,
                  (v) => updateLayout({ panelColumns: v }),
                  (v) => ({ auto: "Auto (wrap)", "1": "1 column", "2": "2 columns", "3": "3 columns" })[v],
                )}
              </td>
            </NumberedRow>
            <tr>
              <td colSpan={2} style={{ padding: "4px 8px" }}>
                <button type="button" data-field="55" data-cmd="55" onClick={resetLayout}>
                  55) Reset layout
                </button>
              </td>
            </tr>
          </tbody>
        </table>
      </Panel>
      <Panel title="About ▾">
        <table>
          <tbody>
            <NumberedRow n={31} label="Web build">
              <td>
                {__BUILD_SHA__} · built {__BUILD_TIME__}
              </td>
            </NumberedRow>
            <NumberedRow n={32} label="API version">
              <td>{apiVersion}</td>
            </NumberedRow>
            <NumberedRow n={33} label="Engine version">
              <td>{engineVersion}</td>
            </NumberedRow>
            <NumberedRow n={34} label="Spec docs">
              <td>
                <a href={import.meta.env.VITE_SPEC_URL ?? "https://github.com/adriandelicdesouza/bloomberg-terminal/blob/main/docs/spec/README.md"} target="_blank" rel="noreferrer">
                  docs/spec
                </a>
              </td>
            </NumberedRow>
          </tbody>
        </table>
      </Panel>
    </div>
  );
}

export default SetPage;
