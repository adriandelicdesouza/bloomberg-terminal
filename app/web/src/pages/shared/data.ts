// Shared helpers for the M3 page files: query-to-panel state and Val wrapping for plain API fields.
// Nothing here computes a financial value. Values stay the API's decimal strings.
import type { UseQueryResult } from "@tanstack/react-query";

import { ApiError } from "../../api/client";
import type { Val } from "../../api/val";
import type { PanelState } from "../../design";

export const SOURCE_API = "API";

/** A plain text field from the API, wrapped so DataTable can show it like any other cell. */
export function asVal(value: string): Val<string> {
  return { status: "ok", value, source: SOURCE_API, as_of: "" };
}

/** A decimal field the API did not send (null), shown as unavailable with the reason. */
export function missingVal(reason: string): Val<string> {
  return { status: "unavailable", reason };
}

/** Map a failed request to the panel state the design system renders (components.md, shared state model). */
export function failureState(error: unknown): PanelState {
  if (error instanceof ApiError) {
    if (error.status >= 500) return { kind: "error", status: error.status, retryInS: 60 };
    if (error.status === 404) return { kind: "unavailable", reason: "API route not available yet", source: SOURCE_API };
    return { kind: "unavailable", reason: error.message, source: SOURCE_API };
  }
  return { kind: "error", status: "network", retryInS: 60 };
}

/** The panel state of a query: loading before any data, a failure, or default when data is present. */
export function queryState<T>(q: Pick<UseQueryResult<T>, "isPending" | "isError" | "error" | "data">): PanelState {
  if (q.isError) return failureState(q.error);
  if (q.data === undefined) return { kind: "loading" };
  return { kind: "default" };
}

/** Panel state from a route that failed while the data is held from a previous fetch (kept, marked by the panel). */
export const LOADING: PanelState = { kind: "loading" };
