import { createContext, useContext, useEffect } from "react";

import type { Command, RouteCtx } from "../codes/route";

export interface ShellApi {
  run: (line: string) => void;
  go?: (route: RouteCtx) => void;
  route: RouteCtx;
  setRows: (rows: Record<number, Command> | null) => void;
  setExport: (fn: (() => string) | null) => void;
  setQuery: (query: string) => void;
  setFields: (fields: number[] | null) => void;
}

export const ShellContext = createContext<ShellApi | null>(null);

export function useShellApi(): ShellApi {
  const api = useContext(ShellContext);
  if (!api) throw new Error("useShellApi outside <Shell>");
  return api;
}

/** Register the visible numbered rows; replaced when the tab, sort or data changes. */
export function useRowNumbers(rows: Record<number, Command>): void {
  // No shell around the page (tests render pages alone): nothing to register.
  const setRows = useContext(ShellContext)?.setRows;
  useEffect(() => {
    if (!setRows) return undefined;
    setRows(rows);
    return () => setRows(null);
  }, [rows, setRows]);
}

/** Register the page's export (returns a status message such as "Exported 12 rows to x.csv"). */
export function useExport(fn: (() => string) | null): void {
  // Pages also render on their own in tests, with no shell around them; then there is nothing to register (#602).
  const api = useContext(ShellContext);
  const setExport = api?.setExport;
  useEffect(() => {
    if (!setExport) return undefined;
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

/** Register the numbered form fields on the page; digits 1-9 focus them when the page has no tabs. */
export function useFieldNumbers(fields: number[]): void {
  const { setFields } = useShellApi();
  const key = fields.join(",");
  useEffect(() => {
    setFields(key === "" ? null : key.split(",").map(Number));
    return () => setFields(null);
  }, [key, setFields]);
}
