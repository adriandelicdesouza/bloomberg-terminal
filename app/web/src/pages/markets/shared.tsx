// Shared loading and state mapping for the M3 markets pages (FX, RATES, WIRP, PRED, MKT).
// Every endpoint returns a Val-shaped body (state-and-data.md). The page shows the API's own reason
// for anything not ok and never formats a value that is not ok.
import { useQuery } from "@tanstack/react-query";
import type { ReactNode } from "react";

import { getVal } from "../../api/get";
import type { Val } from "../../api/val";
import { display } from "../../api/val";
import { Panel, type MenuItem } from "../../design";
import type { PanelState } from "../../design";
import { cssVar } from "../../theme/tokens";

export type Loaded<T> =
  | { kind: "loading" }
  | { kind: "error" }
  | { kind: "unavailable"; reason: string; source?: string; asOf?: string; warming: boolean }
  | { kind: "ok"; value: T; source: string; asOf: string; stale?: string };

/** Map a page-level Val (or query state) to what the page renders. */
export function toLoaded<T>(q: { isPending: boolean; isError: boolean; data?: Val<T> }): Loaded<T> {
  if (q.isPending) return { kind: "loading" };
  if (q.isError || !q.data) return { kind: "error" };
  const v = q.data;
  if (v.status === "ok") return { kind: "ok", value: v.value, source: v.source, asOf: v.as_of };
  if (v.status === "stale") return { kind: "ok", value: v.value, source: v.source, asOf: v.as_of, stale: v.reason };
  return { kind: "unavailable", reason: v.reason, source: v.source, asOf: v.as_of, warming: v.status === "warming_up" };
}

/** The panel state for a non-ok load, or null when the body can render. */
export function guard<T>(l: Loaded<T>): PanelState | null {
  switch (l.kind) {
    case "loading":
      return { kind: "loading" };
    case "error":
      return { kind: "unavailable", reason: "API unreachable" };
    case "unavailable":
      return l.warming
        ? { kind: "warming_up", reason: l.reason, source: l.source, asOf: l.asOf }
        : { kind: "unavailable", reason: l.reason, source: l.source, asOf: l.asOf };
    case "ok":
      return null;
  }
}

/** Query a Val-shaped endpoint. A missing API gives an unavailable Val with its reason, never sample data. */
export function useLoaded<T>(key: string, url: string, opts: { staleTime: number; refetchInterval?: number }): Loaded<T> {
  const q = useQuery({
    queryKey: [key],
    queryFn: () => getVal<T>(url),
    staleTime: opts.staleTime,
    refetchInterval: opts.refetchInterval,
  });
  return toLoaded<T>(q);
}

/** Body-shaped endpoints (status and reason in the body, not a Val wrapper). A body whose status is
 *  unavailable or warming_up is shown as that state with the API's reason; a 404 means the route is not built. */
export interface BodyStatus {
  status?: string | null;
  reason?: string | null;
  as_of?: string | null;
}

export async function getBody<T extends BodyStatus>(url: string): Promise<T | { status: "unavailable"; reason: string }> {
  try {
    const res = await fetch(url, { headers: { Accept: "application/json" } });
    if (!res.ok) return { status: "unavailable", reason: res.status === 404 ? "API route not built yet (HTTP 404)" : `HTTP ${res.status}` };
    return (await res.json()) as T;
  } catch {
    return { status: "unavailable", reason: "API unreachable" };
  }
}

export function useBodyLoaded<T extends BodyStatus>(key: string, url: string, opts: { staleTime: number; refetchInterval?: number }): Loaded<T> {
  const q = useQuery({ queryKey: [key], queryFn: () => getBody<T>(url), staleTime: opts.staleTime, refetchInterval: opts.refetchInterval });
  if (q.isPending) return { kind: "loading" };
  if (q.isError || !q.data) return { kind: "error" };
  const b = q.data;
  if (b.status === "unavailable" || b.status === "warming_up") {
    return { kind: "unavailable", reason: b.reason ?? "unavailable", warming: b.status === "warming_up" };
  }
  return { kind: "ok", value: b as T, source: "API", asOf: (b as BodyStatus).as_of ?? "" };
}

export const MIN = 60_000;

/** One panel: the state is shown in place of the body when the load is not ok. */
export function MarketPanel<T>({
  title,
  menu,
  load,
  children,
}: {
  title: string;
  menu?: MenuItem[];
  load: Loaded<T>;
  children: (value: T) => ReactNode;
}) {
  const state = guard(load);
  return (
    <Panel title={title} menu={menu} state={state ?? { kind: "default" }}>
      {load.kind === "ok" ? (
        <>
          {load.stale && <StaleNote reason={load.stale} />}
          {children(load.value)}
          <p style={{ color: cssVar("text.muted"), margin: "4px 8px", fontSize: "11px" }}>
            Source: {load.source} · As of {load.asOf}
          </p>
        </>
      ) : null}
    </Panel>
  );
}

export function StaleNote({ reason }: { reason: string }) {
  return (
    <p role="status" style={{ color: cssVar("text.warning"), margin: "4px 8px" }}>
      STALE: {reason}
    </p>
  );
}

/** A value cell: formats only ok values; anything else shows n/a with the reason in the title. */
export function Cell({ v, fmt, colour, align = "right" }: { v: Val<string> | undefined; fmt: (s: string) => string; colour?: "sign"; align?: "left" | "right" }) {
  if (!v) return <td style={{ textAlign: align, color: cssVar("text.muted") }}>n/a</td>;
  const text = display(v, fmt);
  const stale = v.status === "stale";
  const reason = v.status === "ok" ? undefined : v.status === "stale" ? v.reason : v.reason;
  let tone = cssVar("text.value");
  if (colour === "sign" && v.status === "ok") {
    const t = v.value.trim();
    tone = t.startsWith("-") ? cssVar("text.down") : /[1-9]/.test(t) ? cssVar("text.up") : cssVar("text.value");
  }
  return (
    <td title={reason} className="num" style={{ textAlign: align, color: v.status === "ok" || stale ? tone : cssVar("text.muted") }}>
      {text}
      {stale ? " STALE" : ""}
    </td>
  );
}

/** Plain text cell (labels, sources, status words). */
export function Text({ children, align = "left" }: { children: ReactNode; align?: "left" | "right" }) {
  return <td style={{ textAlign: align, color: cssVar("text.value") }}>{children}</td>;
}

export function Table({ caption, head, children }: { caption: string; head: string[]; children: ReactNode }) {
  return (
    <table style={{ width: "100%", borderCollapse: "collapse", fontVariantNumeric: "tabular-nums" }}>
      <caption className="sr-only">{caption}</caption>
      <thead>
        <tr>
          {head.map((h) => (
            <th key={h} scope="col" style={{ textAlign: "right", color: cssVar("text.label"), fontWeight: 400, padding: "1px 8px" }}>
              {h}
            </th>
          ))}
        </tr>
      </thead>
      <tbody>{children}</tbody>
    </table>
  );
}
