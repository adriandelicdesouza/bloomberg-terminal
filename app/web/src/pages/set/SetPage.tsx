// SET / 96: Settings (docs/spec/frontend/pages/SET.md). Token lives in this browser only (localStorage
// term.token). The token is never rendered after saving: only "Token: set" or "Token: not set".
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import type { Health, WhoAmI } from "../../api/schema.gen";
import { getJson, TOKEN_KEY } from "../../api/client";
import { NumberedRow, Panel } from "../../design";
import { cssVar } from "../../theme/tokens";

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
              <td>America/Toronto (fixed)</td>
            </NumberedRow>
            <NumberedRow n={22} label="Number locale">
              <td>en-US (fixed)</td>
            </NumberedRow>
          </tbody>
        </table>
      </Panel>
      <Panel title="About ▾">
        <table>
          <tbody>
            <NumberedRow n={31} label="Web build">
              <td>{import.meta.env.VITE_GIT_SHA ?? "unknown"}</td>
            </NumberedRow>
            <NumberedRow n={32} label="API version">
              <td>{apiVersion}</td>
            </NumberedRow>
            <NumberedRow n={33} label="Engine version">
              <td>{engineVersion}</td>
            </NumberedRow>
            <NumberedRow n={34} label="Spec docs">
              <td>docs/spec</td>
            </NumberedRow>
          </tbody>
        </table>
      </Panel>
    </div>
  );
}

export default SetPage;
