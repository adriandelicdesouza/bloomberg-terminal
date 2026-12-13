// Resolution (commands.md, "Resolution order"): a pure function of (line, context, registry).
import { ACTIONS, CODE, EXCHANGES, OCC_OPTION, PAGE_KEY, ROW_REF, TAB_REF, TICKER, tokens } from "./grammar";
import type { Registry } from "./registry";
import type { Command, RouteCtx } from "./route";

export interface ResolveCtx {
  route: RouteCtx | null;
  /** Numbered rows visible on the current view (useRowNumbers). */
  rows?: Record<number, Command>;
  /** Numbered form fields on the current page. */
  fields?: number[];
}

const err = (message: string): Command => ({ kind: "error", message });
const unknown = (x: string) => err(`Unknown code ${x} (type HELP)`);

const FX_CCY = new Set(["USD", "EUR", "GBP", "JPY", "CHF", "CAD", "AUD", "NZD", "SEK", "NOK", "DKK", "MXN", "CNH", "SGD", "HKD", "ZAR", "BRL", "PLN", "TRY"]);

/** "EURUSD" or "EUR/USD" when both halves are known currency codes and differ; else null. */
export function fxPair(token: string): string | null {
  const m = /^([A-Z]{3})\/?([A-Z]{3})$/.exec(token);
  if (!m || m[1] === m[2] || !FX_CCY.has(m[1] as string) || !FX_CCY.has(m[2] as string)) return null;
  return `${m[1]}${m[2]}`;
}

function nav(route: RouteCtx): Command {
  return { kind: "nav", route };
}

function securityRoute(sec: string, func: string, sub?: string): RouteCtx {
  return { kind: "security", sec, func, sub, query: "" };
}

/** The page entry for the current route (security tab or global code). */
function currentEntry(ctx: ResolveCtx, reg: Registry) {
  const r = ctx.route;
  if (!r) return undefined;
  return reg.lookup(r.kind === "global" ? r.code : r.func);
}

function numberRef(t: string, ctx: ResolveCtx, reg: Registry): Command {
  const r = ctx.route;
  if (t.includes(".")) {
    const [n, m] = t.split(".");
    if (r?.kind === "security") {
      const tab = reg.tabs().find((e) => String(e.tab) === n);
      if (tab?.subtabs?.some((s) => String(s.n) === m)) return nav(securityRoute(r.sec, tab.code, t));
    }
    return err(`No tab ${t} on this page`);
  }
  const n = Number(t); // a 1-2 digit row or tab number, not a value
  if (n <= 9 && r?.kind === "security") {
    const tab = reg.tabs().find((e) => e.tab === n);
    return tab ? nav(securityRoute(r.sec, tab.code)) : err(`No tab ${t} on this page`);
  }
  if (n <= 9 && r?.kind === "global") {
    const page = reg.lookup(r.code);
    const tab = page?.pageTabs?.find((t) => t.n === n);
    if (page && tab) return nav({ kind: "global", code: page.code, query: n === 1 ? "" : `tab=${n}` });
  }
  if (n <= 9 && ctx.fields?.includes(n)) return { kind: "field", n };
  const row = ctx.rows?.[n];
  if (row) return { kind: "row", n, command: row };
  return err(`No row ${t} on this page`);
}

/** Resolve one line. Step 4 (securities) returns a `lookup` command for the async resolver. */
export function resolve(line: string, ctx: ResolveCtx, reg: Registry): Command | null {
  const toks = tokens(line);
  const [first, ...rest] = toks;
  if (first === undefined) return null;

  // 0. Actions
  if (toks.length === 1 && ACTIONS.has(first)) {
    if (first === "95") return { kind: "export" };
    if (first === "96") return { kind: "settings" };
    return { kind: "back" };
  }

  // 1. Page-local keys
  if (toks.length === 1 && (PAGE_KEY.test(first) || /^[A-Z]{2,8}$/.test(first))) {
    const entry = currentEntry(ctx, reg);
    const key = entry?.pageKeys?.find((k) => k.key === first);
    if (key && ctx.route) return key.run(ctx.route);
  }

  // 1b. Page-local two-word commands (`SORT IVR`, `BARS 4H`): the key must take an argument.
  if (toks.length === 2 && ctx.route && rest[0] !== undefined) {
    const entry = currentEntry(ctx, reg);
    const key = entry?.pageKeys?.find((k) => k.key === first && k.arg);
    if (key?.arg) return key.arg(rest[0], ctx.route);
  }

  // 2. Numbers
  if (toks.length === 1 && (TAB_REF.test(first) || ROW_REF.test(first))) return numberRef(first, ctx, reg);

  // 3. Global codes (a following exchange code means a ticker: FX US)
  const entry = CODE.test(first) ? reg.lookup(first) : undefined;
  const exchangeNext = rest[0] !== undefined && EXCHANGES.has(rest[0]);
  if (entry && !exchangeNext) {
    if (entry.status === "planned") return { kind: "info", message: `${first} is planned for a later milestone (${entry.milestone})` };
    const globalUse = entry.scope === "global" || (entry.scope === "both" && ctx.route?.kind !== "security");
    if (!globalUse) {
      if (rest.length) return unknown(toks.join(" "));
      if (ctx.route?.kind === "security") return nav(securityRoute(ctx.route.sec, entry.code));
      return err(`${first} needs a security (type <TICKER> ${first})`);
    }
    if (entry.args && !entry.args.check(rest)) return err(`${first} expects ${entry.args.text} (type HELP)`);
    // "PORT 2" is the same as typing 2 on PORT: a page's own tab number.
    const tabNumber = rest.length === 1 ? rest[0] : undefined;
    if (tabNumber !== undefined && entry.pageTabs?.some((t) => String(t.n) === tabNumber)) {
      return nav({ kind: "global", code: entry.code, query: tabNumber === "1" ? "" : `tab=${tabNumber}` });
    }
    if (!entry.args && rest.length) return err(`${first} takes no arguments (type HELP)`);
    return nav({ kind: "global", code: entry.code, arg: rest.length ? rest.join(" ") : undefined, query: "" });
  }

  // 3b. FX pairs (EURUSD, EUR/USD): two known currency codes go to FX research, not a security lookup.
  const pair = fxPair(toks.length === 1 ? first : "");
  if (pair) {
    const fx = reg.lookup("FX");
    if (fx) return nav({ kind: "global", code: fx.code, arg: pair, query: "" });
  }

  // 4. Securities (tickers and OCC option symbols)
  if (TICKER.test(first) || OCC_OPTION.test(first)) {
    let i = 0;
    let exch: string | undefined;
    if (rest[i] !== undefined && EXCHANGES.has(rest[i] as string)) exch = rest[i++];
    let func = OCC_OPTION.test(first) ? "DES" : "VAL";
    let sub: string | undefined;
    const fn = rest[i];
    // `<TICKER> ALRT`: a global page that takes the ticker as its argument.
    const prefill = fn !== undefined ? reg.lookup(fn) : undefined;
    if (prefill?.tickerArg && prefill.scope === "global" && rest.length === 1) {
      return nav({ kind: "global", code: prefill.code, arg: first, query: "" });
    }
    let explicitFunc = false;
    if (fn !== undefined && !TAB_REF.test(fn)) {
      const e = reg.lookup(fn);
      if (!e || !reg.isSecurityFunc(fn)) return unknown(fn);
      if (e.status === "planned") return { kind: "info", message: `${fn} is planned for a later milestone (${e.milestone})` };
      func = e.code;
      explicitFunc = true;
      i++;
    }
    const ref = rest[i];
    if (ref !== undefined) {
      if (!TAB_REF.test(ref)) return unknown(ref);
      const [n, m] = ref.split(".");
      const tab = reg.tabs().find((e) => String(e.tab) === n);
      if (!tab || (explicitFunc && tab.code !== func)) return err(`No tab ${ref} on this page`);
      if (m !== undefined && !tab.subtabs?.some((s) => String(s.n) === m)) return err(`No tab ${ref} on this page`);
      func = tab.code;
      sub = m !== undefined ? ref : undefined;
      i++;
    }
    if (i < rest.length) return unknown(rest[i] as string);
    return { kind: "lookup", ticker: first, exch, func, sub, label: exch ? `${first} ${exch}` : first };
  }

  // 5. Error
  return unknown(first);
}

/** Result of GET /api/instruments/resolve, as the shell sees it. */
export type LookupResult =
  | { kind: "found"; sec: string }
  | { kind: "not_found" }
  | { kind: "ambiguous"; candidates: string[] }
  | { kind: "unavailable"; reason: string };

/** Message area text while a lookup runs. */
export function lookingUp(x: string): string {
  return `Looking up ${x}…`;
}

/** Turn a lookup result into the final command. */
export function afterLookup(cmd: Extract<Command, { kind: "lookup" }>, result: LookupResult): Command {
  const x = cmd.label;
  switch (result.kind) {
    case "found":
      return nav(securityRoute(result.sec, cmd.func, cmd.sub));
    case "not_found":
      return err(`No security found for ${x}`);
    case "ambiguous":
      return err(`${x} matches several securities: ${result.candidates.join(", ")} (type one with its exchange)`);
    case "unavailable":
      return err(`Cannot look up ${x} right now: ${result.reason}`);
  }
}
