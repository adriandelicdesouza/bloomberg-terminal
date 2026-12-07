// The tagged-union value type (docs/spec/frontend/state-and-data.md).
// `value` is a decimal string for money, prices, rates, percentages and Greeks, and an ISO
// string for dates. The browser formats it; it never does arithmetic on it.
export type Status = "ok" | "unavailable" | "warming_up" | "stale";

export type Flag =
  | "stale"
  | "missing"
  | "non_us_filer"
  | "quote_rejected"
  | "model_mark"
  | "extrapolated"
  | "warming_up"
  | "fx_missing"
  | "conflict"
  | "venue_gap"
  | "projected";

export type Val<T = string> =
  | { status: "ok"; value: T; source: string; as_of: string; flags?: Flag[] }
  | { status: "stale"; value: T; source: string; as_of: string; reason: string; flags?: Flag[] }
  | { status: "unavailable" | "warming_up"; reason: string; source?: string; as_of?: string };

export function isOk<T>(v: Val<T>): v is Extract<Val<T>, { status: "ok" }> {
  return v.status === "ok";
}

/** Formatted text for an ok value, else "n/a". Only ok values are formatted: a stale value is shown
 *  through ValueCell with its badge, never as plain text, and a missing value is never formatted. */
export function display<T>(v: Val<T>, fmt: (value: T) => string): string {
  return v.status === "ok" ? fmt(v.value) : "n/a";
}

/** Why a value is not plainly ok, or null when it is. */
export function reason<T>(v: Val<T>): string | null {
  return v.status === "ok" ? null : v.reason;
}

const FLAGS: ReadonlySet<string> = new Set<Flag>([
  "stale",
  "missing",
  "non_us_filer",
  "quote_rejected",
  "model_mark",
  "extrapolated",
  "warming_up",
  "fx_missing",
  "conflict",
  "venue_gap",
  "projected",
]);

/** The wire shape of a Val as the generated schema types it: status is a plain string and value may be null.
 *  Structurally matches every generated Val, OkVal, StaleVal and MissingVal type. */
export interface WireVal<T = string> {
  status: string;
  value?: T | null;
  reason?: string | null;
  source?: string | null;
  as_of?: string | null;
  flags?: string[];
}

/** Narrow a wire value to the Val union. An ok or stale status without a value is unavailable, never a guess. */
export function fromWire<T = string>(w: WireVal<T>): Val<T> {
  const flags = w.flags?.filter((f): f is Flag => FLAGS.has(f));
  if (w.value != null && w.status === "ok") {
    return { status: "ok", value: w.value, source: w.source ?? "", as_of: w.as_of ?? "", ...(flags ? { flags } : {}) };
  }
  if (w.value != null && w.status === "stale") {
    return { status: "stale", value: w.value, source: w.source ?? "", as_of: w.as_of ?? "", reason: w.reason ?? "stale", ...(flags ? { flags } : {}) };
  }
  if (w.status === "warming_up") return { status: "warming_up", reason: w.reason ?? "warming up", source: w.source ?? undefined, as_of: w.as_of ?? undefined };
  return { status: "unavailable", reason: w.reason ?? (w.status === "ok" || w.status === "stale" ? "no value" : "unavailable"), source: w.source ?? undefined, as_of: w.as_of ?? undefined };
}
