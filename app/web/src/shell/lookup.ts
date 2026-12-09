// Security lookup through GET /api/instruments/resolve (#98/#112), cached per ticker for the session.
import type { LookupResult } from "../codes/resolve";

export type Lookup = (ticker: string, exch?: string) => Promise<LookupResult>;

const cache = new Map<string, LookupResult>();

/** Response shape assumed until #112 publishes the generated type. */
interface ResolveResponse {
  matches?: { ticker: string; exchange?: string }[];
}

export const apiLookup: Lookup = async (ticker, exch) => {
  const key = `${ticker} ${exch ?? ""}`;
  const hit = cache.get(key);
  if (hit) return hit;
  const q = new URLSearchParams({ q: ticker });
  if (exch) q.set("exch", exch);
  let result: LookupResult;
  try {
    const res = await fetch(`/api/instruments/resolve?${q}`);
    if (res.status === 404) {
      // The legacy server answers an unknown route with {"error":"Not found","path":...}: the lookup is not served,
      // which is different from an unknown ticker.
      const body = (await res.clone().json().catch(() => null)) as { error?: string; path?: string } | null;
      result =
        body?.error === "Not found" && body.path?.startsWith("/api/instruments")
          ? { kind: "unavailable", reason: "security lookup needs the platform API" }
          : { kind: "not_found" };
    }
    else if (!res.ok) result = { kind: "unavailable", reason: `HTTP ${res.status}` };
    else {
      const body = (await res.json()) as ResolveResponse;
      const names = (body.matches ?? []).map((m) => (m.exchange && m.exchange !== "US" ? `${m.ticker} ${m.exchange}` : m.ticker));
      if (names.length === 0) result = { kind: "not_found" };
      else if (names.length > 1) result = { kind: "ambiguous", candidates: (body.matches ?? []).map((m) => `${m.ticker} ${m.exchange ?? "US"}`) };
      else result = { kind: "found", sec: names[0] ?? ticker };
    }
  } catch {
    result = { kind: "unavailable", reason: "network" };
  }
  if (result.kind !== "unavailable") cache.set(key, result);
  return result;
};
