// SET / 96: Settings (docs/spec/frontend/pages/SET.md). Token lives in this browser only (localStorage
// term.token). The token is never rendered after saving: only "Token: set" or "Token: not set".
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { Health, WhoAmI } from "../../api/schema.gen";
import { getJson, TOKEN_KEY } from "../../api/client";
import { NumberedRow, Panel } from "../../design";
import { cssVar, DEFAULT_HEADER_COLOR, DEFAULT_TEXT_COLOR } from "../../theme/tokens";
import { applyTheme, BASE_CURRENCIES, loadPrefs, NUMBER_LOCALES, savePrefs, THEMES, TIME_ZONES, REFRESH_SECONDS, type Prefs } from "./prefs";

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
    applyTheme(next.theme, next.headerColor, next.textColor);
    setMessage(savePrefs(next) ? "Preferences saved" : "Browser storage is unavailable");
  };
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

  return (
    <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "8px" }}>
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
