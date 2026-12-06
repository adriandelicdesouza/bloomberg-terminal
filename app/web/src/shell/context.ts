import { createContext, useContext, useEffect } from "react";

import type { Command, RouteCtx } from "../codes/route";

export interface ShellApi {
  run: (line: string) => void;
  route: RouteCtx;
  setRows: (rows: Record<number, Command> | null) => void;
  setExport: (fn: (() => string) | null) => void;
  setQuery: (query: string) => void;
}

export const ShellContext = createContext<ShellApi | null>(null);

export function useShellApi(): ShellApi {
  const api = useContext(ShellContext);
  if (!api) throw new Error("useShellApi outside <Shell>");
  return api;
}

/** Register the visible numbered rows; replaced when the tab, sort or data changes. */
export function useRowNumbers(rows: Record<number, Command>): void {
  const { setRows } = useShellApi();
  useEffect(() => {
    setRows(rows);
    return () => setRows(null);
  }, [rows, setRows]);
}

/** Register the page's export (returns a status message such as "Exported 12 rows to x.csv"). */
export function useExport(fn: (() => string) | null): void {
  const { setExport } = useShellApi();
  useEffect(() => {
    setExport(fn);
    return () => setExport(null);
  }, [fn, setExport]);
}

/** Page-local view state in the URL query; defaults are omitted from the URL. */
export function useQueryParam(name: string, fallback: string): [string, (value: string) => void] {
  const { route, setQuery } = useShellApi();
  const params = new URLSearchParams(route.query);
  const value = params.get(name) ?? fallback;
  const set = (v: string) => {
    const next = new URLSearchParams(route.query);
    if (v === fallback) next.delete(name);
    else next.set(name, v);
    setQuery(next.toString());
  };
  return [value, set];
}
