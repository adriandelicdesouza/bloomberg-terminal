// Shared data access for the M3 pages. Each endpoint answers with its own JSON body, so a failed
// request becomes an explicit "unavailable" with the API reason. Nothing is substituted for it.
import { useQuery } from "@tanstack/react-query";

import type { Val } from "../../api/val";
import type { PanelState } from "../../design";

export type Loaded<T> = { kind: "ok"; data: T } | { kind: "unavailable"; reason: string; status: number | null };

/** GET a page endpoint. 404 means the route is not built yet; a 503 body may carry its own reason. */
export async function fetchLoaded<T>(url: string): Promise<Loaded<T>> {
  try {
    const res = await fetch(url, { headers: { Accept: "application/json" } });
    if (!res.ok) {
      let reason = res.status === 404 ? "API route not built yet (HTTP 404)" : `HTTP ${res.status}`;
      try {
        const body = (await res.json()) as { reason?: unknown; detail?: unknown };
        if (typeof body.reason === "string") reason = body.reason;
      } catch {
        /* keep the HTTP reason */
      }
      return { kind: "unavailable", reason, status: res.status };
    }
    const body = (await res.json()) as T;
    // Body-shaped routes carry their own state: an unavailable or warming_up body shows its reason.
    const st = (body as { status?: unknown; reason?: unknown }).status;
    if (st === "unavailable" || st === "warming_up") {
      const reason = (body as { reason?: unknown }).reason;
      return { kind: "unavailable", reason: typeof reason === "string" ? reason : "unavailable", status: res.status };
    }
    return { kind: "ok", data: body };
  } catch {
    return { kind: "unavailable", reason: "API unreachable", status: null };
  }
}

export function useLoaded<T>(key: unknown[], url: string | null, staleTime: number, refetchInterval: number | false = false) {
  return useQuery<Loaded<T>>({
    queryKey: key,
    queryFn: () => fetchLoaded<T>(url ?? ""),
    enabled: url !== null,
    staleTime,
    refetchInterval,
    // Polling stops while the tab is hidden and resumes when it is visible again.
    refetchIntervalInBackground: false,
  });
}

/** Panel state for a loaded response. Loading until the first answer. */
export function loadedState<T>(q: { data?: Loaded<T> }): PanelState {
  if (q.data === undefined) return { kind: "loading" };
  return q.data.kind === "ok" ? { kind: "default" } : { kind: "unavailable", reason: q.data.reason };
}

/** A non-monetary text field as a Val, for DataTable columns. Its source is the API it came from. */
export function text(value: string, source = "API"): Val<string> {
  return { status: "ok", value, source, as_of: "" };
}

/** Sign-prefixed formatter for change columns. The sign is read from the text, never computed. */
export function signed(fmt: (s: string) => string): (s: string) => string {
  return (s) => {
    const shown = fmt(s);
    return s.trim().startsWith("-") || !/[1-9]/.test(s) ? shown : `+${shown}`;
  };
}
