// Routes and the resolved command form (docs/spec/frontend/commands.md).

export type RouteCtx =
  | { kind: "global"; code: string; arg?: string; query: string }
  | { kind: "security"; sec: string; func: string; sub?: string; query: string };

export type Command =
  | { kind: "nav"; route: RouteCtx }
  | { kind: "back" }
  | { kind: "export" }
  | { kind: "settings" }
  | { kind: "local"; key: string }
  | { kind: "row"; n: number; command: Command }
  | { kind: "field"; n: number }
  | { kind: "lookup"; ticker: string; exch?: string; func: string; sub?: string; label: string }
  | { kind: "error"; message: string }
  | { kind: "info"; message: string };

const enc = (s: string) => encodeURIComponent(s);

/** "/AAPL/SURF/3.2", "/ECO/CPIAUCSL", "/SHOP%20CN/VAL" (query not included). */
export function path(r: RouteCtx): string {
  if (r.kind === "global") return r.arg ? `/${r.code}/${enc(r.arg)}` : `/${r.code}`;
  return `/${enc(r.sec)}/${r.func}${r.sub ? `/${r.sub}` : ""}`;
}

export function url(r: RouteCtx): string {
  return path(r) + (r.query ? `?${r.query}` : "");
}

/** Breadcrumb label: "AAPL SURF 3.2", "PORT", "ECO CPIAUCSL". */
export function label(r: RouteCtx): string {
  if (r.kind === "global") return r.arg ? `${r.code} ${r.arg}` : r.code;
  return [r.sec, r.func, r.sub].filter(Boolean).join(" ");
}

/** Same page and same query: PORT and PORT?tab=2 are different routes (tabs and ranges live in the query). */
export function sameRoute(a: RouteCtx, b: RouteCtx): boolean {
  return url(a) === url(b);
}
