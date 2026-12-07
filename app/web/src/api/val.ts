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
