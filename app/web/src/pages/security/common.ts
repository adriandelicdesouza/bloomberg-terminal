// Shared helpers for the security pages (docs/spec/frontend/pages/SEC.md).
// - Resolves the route's ticker to an instrument id once per session.
// - Fetches a security tab's JSON. A failed request becomes a Val with the API's reason; the browser
//   never shows a blank or a made-up value.
// - Maps a Val to the panel state that the design layer draws (loading, unavailable, warming_up).
import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";

import type { Val } from "../../api/val";
import type { PanelState } from "../../design/states";
import { pct, pctChg, price } from "../../format";
import { LOCAL_KEY_EVENT } from "../../shell/events";

export const TEN_MINUTES = 10 * 60 * 1000;
export const ONE_HOUR = 60 * 60 * 1000;
export const ONE_DAY = 24 * ONE_HOUR;

/** The instrument for a security route, once resolved. */
export type SecId = { kind: "loading" } | { kind: "found"; id: number } | { kind: "unavailable"; reason: string };

export interface ResolveBody {
  matches?: { id: number; ticker: string; exchange?: string }[];
}

/** GET /api/instruments/resolve. Unknown ticker: "No security found for X". Several matches: listed. */
export async function resolveSecurity(sec: string): Promise<SecId> {
  const [ticker = "", exch] = sec.split(" ");
  const q = new URLSearchParams({ q: ticker });
  if (exch) q.set("exch", exch);
  try {
    const res = await fetch(`/api/instruments/resolve?${q}`, { headers: { Accept: "application/json" } });
    if (res.status === 404) {
      // The legacy server answers an unknown route with {"error":"Not found","path":...}. That is not the same as
      // an unknown ticker, so say the lookup is not served instead of implying the security does not exist.
      const body = (await res.clone().json().catch(() => null)) as { error?: string; path?: string } | null;
      if (body?.error === "Not found" && body.path?.startsWith("/api/instruments")) {
        return { kind: "unavailable", reason: `Security lookup is not served by this API (${sec}); needs the platform API` };
      }
      return { kind: "unavailable", reason: `No security found for ${sec}` };
    }
    if (res.status === 422) {
      // The API names the reason (for example, a listing in a currency it does not hold yet).
      const body = (await res.clone().json().catch(() => null)) as { detail?: unknown } | null;
      if (typeof body?.detail === "string") return { kind: "unavailable", reason: body.detail };
    }
    if (!res.ok) return { kind: "unavailable", reason: `HTTP ${res.status}` };
    const matches = ((await res.json()) as ResolveBody).matches ?? [];
    if (matches.length === 0) return { kind: "unavailable", reason: `No security found for ${sec}` };
    if (matches.length > 1) {
      const names = matches.map((m) => `${m.ticker} ${m.exchange ?? "US"}`).join(", ");
      return { kind: "unavailable", reason: `Ambiguous ${sec}: choose ${names}` };
    }
    const first = matches[0];
    if (!first) return { kind: "unavailable", reason: `No security found for ${sec}` };
    return { kind: "found", id: first.id };
  } catch {
    return { kind: "unavailable", reason: "API unreachable" };
  }
}

export function useSecurityId(sec: string): SecId {
  const q = useQuery({ queryKey: ["security-id", sec], queryFn: () => resolveSecurity(sec), staleTime: Infinity, enabled: sec !== "" });
  return q.data ?? { kind: "loading" };
}

const VAL_STATUSES = ["ok", "stale", "unavailable", "warming_up"];

/**
 * GET a tab body. Three server shapes: a Val wrapper ({status, value, ...}); a body with its own status and
 * reason (unavailable or warming_up, the state is shown with that reason); a plain body (ok, its as_of kept).
 */
export async function fetchSec<T extends { as_of?: string | null }>(url: string): Promise<Val<T>> {
  try {
    const res = await fetch(url, { headers: { Accept: "application/json" } });
    const body = (await res.json().catch(() => null)) as (T & { status?: string; reason?: string | null; value?: T; detail?: unknown }) | null;
    if (!res.ok) {
      if (body && typeof body.status === "string" && VAL_STATUSES.includes(body.status)) return body as unknown as Val<T>;
      const detail = body && typeof body.detail === "string" ? body.detail : null;
      return { status: "unavailable", reason: detail ?? `HTTP ${res.status}` };
    }
    if (body && "value" in body && typeof body.status === "string" && VAL_STATUSES.includes(body.status)) {
      return body as unknown as Val<T>;
    }
    if (body && (body.status === "unavailable" || body.status === "warming_up")) {
      const reason = typeof body.reason === "string" ? body.reason : "unavailable";
      return body.status === "warming_up" ? { status: "warming_up", reason } : { status: "unavailable", reason };
    }
    return { status: "ok", value: body as T, source: "API", as_of: body?.as_of ?? "" };
  } catch {
    return { status: "unavailable", reason: "API unreachable" };
  }
}

/** A security tab's data, keyed by instrument id. Undefined while loading. */
export function useSecData<T extends { as_of?: string | null }>(id: SecId, name: string, path: (id: number) => string, staleMs: number): Val<T> | undefined {
  const found = id.kind === "found" ? id.id : null;
  const q = useQuery({
    queryKey: [name, found],
    queryFn: () => fetchSec<T>(path(found as number)),
    enabled: found !== null,
    staleTime: staleMs,
  });
  if (id.kind === "unavailable") return { status: "unavailable", reason: id.reason };
  return q.data;
}

/** Maps a Val to the panel state: undefined is loading; ok and stale render their values. */
export function panelState(v: Val<unknown> | undefined): PanelState {
  if (v === undefined) return { kind: "loading" };
  if (v.status === "unavailable") return { kind: "unavailable", reason: v.reason, source: v.source, asOf: v.as_of };
  if (v.status === "warming_up") return { kind: "warming_up", reason: v.reason, source: v.source, asOf: v.as_of };
  return { kind: "default" };
}

/** Applies f to ok and stale values only. Other states pass through unchanged. */
export function mapVal<T, U>(v: Val<T> | null | undefined, f: (t: T) => U): Val<U> {
  if (v == null) return { status: "unavailable", reason: "no value" };
  if (v.status === "ok" || v.status === "stale") return { ...v, value: f(v.value) } as Val<U>;
  return v;
}

/** Formatters per the view's `format` string (ValRow.format, Column formats). */
export const FORMATS: Record<string, (s: string) => string> = {
  price,
  pct: (s) => pct(s),
  pctChg,
  range: (s) => s,
  text: (s) => s,
};

const plainText = (s: string) => s;

export function formatVal(v: Val<string>, format: string): Val<string> {
  const f = FORMATS[format] ?? plainText;
  return mapVal(v, f);
}

/** Text for a plain value shown with its state (not a table cell). */
export function valText<T>(v: Val<T> | undefined, fmt: (t: T) => string): string {
  if (v === undefined) return "Loading…";
  if (v.status === "ok" || v.status === "stale") return fmt(v.value);
  return v.status === "warming_up" ? `warming up: ${v.reason}` : `n/a: ${v.reason}`;
}

/** The "SAMPLE DATA" label used by test fixtures only. */
export const SAMPLE_LABEL = "SAMPLE DATA";

/** Runs `onKey` with a page-local key ("Q", "L", ...) that the shell delivers as a `local` command. */
export function usePageKey(onKey: (key: string) => void): void {
  useEffect(() => {
    const listener = (e: Event) => onKey(String((e as CustomEvent<string>).detail));
    window.addEventListener(LOCAL_KEY_EVENT, listener);
    return () => window.removeEventListener(LOCAL_KEY_EVENT, listener);
  }, [onKey]);
}

/** The route's query with one parameter set; defaults are omitted from the URL (commands.md). */
export function queryWith(query: string, key: string, value: string | null): string {
  const q = new URLSearchParams(query);
  if (value === null) q.delete(key);
  else q.set(key, value);
  return q.toString();
}
