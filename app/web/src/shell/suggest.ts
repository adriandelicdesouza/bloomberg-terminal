// Command-line suggestions: page codes, FX pairs and asset classes (local), plus tickers and company names (API).
import { useEffect, useState } from "react";

import type { Registry } from "../codes/registry";

export interface Suggestion {
  /** Text put on the command line when picked. */
  fill: string;
  label: string;
  detail: string;
  /** Asset class or kind of thing: Function, FX, Equity, ... */
  kind: string;
}

const FX_PAIRS = ["EURUSD", "GBPUSD", "USDJPY", "USDCHF", "USDCAD", "AUDUSD", "NZDUSD", "EURGBP", "EURJPY", "GBPJPY"];
/** Asset class words and the page code each opens. */
const ASSET_CLASSES: { word: string; code: string; detail: string }[] = [
  { word: "FOREX", code: "FX", detail: "Asset class: currencies" },
  { word: "CURRENCY", code: "FX", detail: "Asset class: currencies" },
  { word: "RATES", code: "RATES", detail: "Asset class: rates and curves" },
];

const MAX = 8;

/** Matches that need no network: codes, FX pairs, asset classes. */
export function localSuggestions(line: string, registry: Registry): Suggestion[] {
  const q = line.trim().toUpperCase();
  if (!q || q.includes(" ")) return [];
  const out: Suggestion[] = [];
  for (const e of registry.all()) {
    if (e.status === "planned") continue;
    if (e.code.startsWith(q) || (e.aliases ?? []).some((a) => a.startsWith(q))) out.push({ fill: e.code, label: e.code, detail: e.help, kind: "Function" });
  }
  const bare = q.replace("/", "");
  for (const p of FX_PAIRS) if (p.startsWith(bare) && bare.length >= 2) out.push({ fill: p, label: `${p.slice(0, 3)}/${p.slice(3)}`, detail: "FX pair", kind: "FX" });
  for (const a of ASSET_CLASSES) if (a.word.startsWith(q) && q.length >= 2 && registry.lookup(a.code)) out.push({ fill: a.code, label: a.word, detail: a.detail, kind: "Asset class" });
  return out;
}

interface InstrumentWire {
  display_symbol: string;
  name: string;
  kind: string;
}

/** Tickers and company names from GET /api/instruments?q=. Failures return nothing: the line still works. */
export async function instrumentSuggestions(q: string, signal?: AbortSignal): Promise<Suggestion[]> {
  try {
    const res = await fetch(`/api/instruments?${new URLSearchParams({ q, limit: "6" })}`, { signal });
    if (!res.ok) return [];
    const body = (await res.json()) as { items?: InstrumentWire[] };
    return (body.items ?? []).slice(0, 6).map((i) => ({ fill: i.display_symbol.toUpperCase(), label: i.display_symbol, detail: i.name, kind: i.kind }));
  } catch {
    return [];
  }
}

/** Suggestions for the current line; the API part is debounced. */
export function useSuggestions(line: string, registry: Registry, enabled = true): Suggestion[] {
  const [remote, setRemote] = useState<{ q: string; items: Suggestion[] }>({ q: "", items: [] });
  const q = line.trim();
  useEffect(() => {
    if (!enabled || q.length < 2 || q.includes(" ") || typeof fetch === "undefined") return undefined;
    const ctl = new AbortController();
    const t = setTimeout(() => {
      void instrumentSuggestions(q, ctl.signal).then((items) => {
        if (!ctl.signal.aborted) setRemote({ q, items });
      });
    }, 200);
    return () => {
      clearTimeout(t);
      ctl.abort();
    };
  }, [q, enabled]);
  if (!enabled || !q) return [];
  const local = localSuggestions(q, registry);
  const seen = new Set(local.map((s) => s.fill));
  const api = remote.q === q ? remote.items.filter((s) => !seen.has(s.fill)) : [];
  return [...local, ...api].slice(0, MAX);
}
