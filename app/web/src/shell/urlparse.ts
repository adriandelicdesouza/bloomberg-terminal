// Client URL -> route (commands.md, "URLs"). First segment: global codes first, else a security.
import { OCC_OPTION } from "../codes/grammar";
import type { Registry } from "../codes/registry";
import { OCC_OPTION } from "../codes/grammar";
import type { RouteCtx } from "../codes/route";

export type Parsed = { route: RouteCtx; redirect?: boolean; message?: string };

const HELP: RouteCtx = { kind: "global", code: "HELP", query: "" };

export function parseUrl(pathname: string, search: string, reg: Registry): Parsed {
  const query = search.replace(/^\?/, "");
  const segs = pathname.split("/").filter(Boolean).map((s) => decodeURIComponent(s).toUpperCase());
  const [first, second, third] = segs;
  if (first === undefined) return { route: { kind: "global", code: "PORT", query: "" }, redirect: true };
  const unknown = (): Parsed => ({ route: HELP, redirect: true, message: `Unknown page ${pathname} (type HELP)` });
  const entry = reg.lookup(first);
  if (entry && entry.scope !== "security" && !first.includes(" ")) {
    if (third !== undefined) return unknown();
    return { route: { kind: "global", code: entry.code, arg: second, query }, redirect: entry.code !== first };
  }
  if (!/^[A-Z0-9.^=-]{1,12}( [A-Z]{2})?$/.test(first) && !OCC_OPTION.test(first)) return unknown();
  const func = second ?? "VAL";
  const fn = reg.lookup(func);
  if (!fn || !reg.isSecurityFunc(func)) return unknown();
  if (third !== undefined) {
    const ok = fn.subtabs?.some((s) => s.key === third);
    if (!ok) return unknown();
  }
  return { route: { kind: "security", sec: first, func: fn.code, sub: third, query }, redirect: second === undefined };
}
