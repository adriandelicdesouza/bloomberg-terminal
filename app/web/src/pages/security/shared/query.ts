// Route helpers for page-local keys and view state. Pure functions: no React, no API.
import type { Command, RouteCtx } from "../../../codes/route";

export function getParam(r: RouteCtx, name: string): string | null {
  return new URLSearchParams(r.query).get(name);
}

/** Set or remove (null or "") one query parameter, keeping the others. */
export function setParam(r: RouteCtx, name: string, value: string | null): RouteCtx {
  const p = new URLSearchParams(r.query);
  if (value === null || value === "") p.delete(name);
  else p.set(name, value);
  return { ...r, query: p.toString() } as RouteCtx;
}

export function nav(route: RouteCtx): Command {
  return { kind: "nav", route };
}

export function info(message: string): Command {
  return { kind: "info", message };
}

/** Next item in a fixed cycle; an unknown current value starts the cycle at its first item. */
export function cycle<T extends string>(items: readonly T[], current: string): T {
  const i = items.indexOf(current as T);
  return items[(i + 1) % items.length] ?? items[0] as T;
}

export function secId(r: RouteCtx): string {
  return r.kind === "security" ? r.sec : "";
}
