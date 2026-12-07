// Maps request and Val states to the Panel states of components.md. A failed route shows its
// reason; no value is made up and nothing is formatted unless it is ok.
import type { ApiError } from "../../../api/client";
import type { PanelState } from "../../../design";
import type { Val } from "../../../api/val";

export interface RequestLike {
  isPending: boolean;
  isError: boolean;
  error: unknown;
}

export function requestState(q: RequestLike): PanelState | null {
  if (q.isPending) return { kind: "loading" };
  if (q.isError) {
    const e = q.error as Partial<ApiError> | undefined;
    if (e?.status === 404) return { kind: "unavailable", reason: "API route not available yet (HTTP 404)" };
    if (typeof e?.status === "number") return { kind: "unavailable", reason: `API error (HTTP ${e.status})` };
    return { kind: "unavailable", reason: "API unreachable" };
  }
  return null;
}

/** Panel state for a whole section whose status is one Val. */
export function valState(v: Val<unknown>): PanelState | null {
  if (v.status === "unavailable") return { kind: "unavailable", reason: v.reason, source: v.source, asOf: v.as_of };
  if (v.status === "warming_up") return { kind: "warming_up", reason: v.reason, source: v.source, asOf: v.as_of };
  return null;
}

/** Shows a label, never a fake value: `n/a` for a missing value, the reason in its tooltip. */
/** A label or source string as an ok Val, so every column is a Val column. */
export function text(value: string): Val {
  return { status: "ok", value, source: "", as_of: "" };
}

export function naText(v: Val<unknown>, fmt: (value: string) => string): string {
  return v.status === "ok" || v.status === "stale" ? fmt(String(v.value)) : "n/a";
}
