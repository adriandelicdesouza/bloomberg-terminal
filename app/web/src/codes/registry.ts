// Code registry (commands.md, "Registry interface"). Pages call register() from their register.ts.
import type { ComponentType, LazyExoticComponent } from "react";

import type { Command, RouteCtx } from "./route";

export type Scope = "global" | "security" | "both";

export interface Hint {
  key: string;
  text: string;
  command: string;
}

export interface PageKey {
  key: string;
  label: string;
  run: (ctx: RouteCtx) => Command;
  /** Two-word form `KEY <ARG>` (e.g. `SORT IVR`, `BARS 4H`). The key is a word then; receives the word after the key. */
  arg?: (value: string, ctx: RouteCtx) => Command;
}

export interface ArgSpec {
  /** Human text for the error message, e.g. "ADD <TICKER> or DEL <TICKER>". */
  text: string;
  /** True when the args are acceptable. */
  check: (args: string[]) => boolean;
}

export interface PageProps {
  route: RouteCtx;
}

export interface CodeEntry {
  code: string;
  scope: Scope;
  aliases?: string[];
  title: string;
  context?: (ctx: RouteCtx) => string;
  subtitle?: (ctx: RouteCtx) => string;
  strip: "quote" | "portfolio";
  tab?: number;
  tabLabel?: string;
  subtabs?: { n: number; label: string; key: string }[];
  /** Function tabs on a global page (PORT 1-4): typed as the number, kept in the `tab` query. */
  pageTabs?: { n: number; label: string }[];
  hints: Hint[];
  pageKeys?: PageKey[];
  args?: ArgSpec;
  status: "live" | "planned";
  milestone: "M3" | "M4" | "M5" | "M6";
  help: string;
  exportable?: boolean;
  /** `<TICKER> <CODE>` opens this global page with the ticker as its route arg (ALRT prefills New Rule). */
  tickerArg?: boolean;
  page?: LazyExoticComponent<ComponentType<PageProps>>; // set when the page issue lands
}

export class Registry {
  private byCode = new Map<string, CodeEntry>();
  private names = new Map<string, CodeEntry>();

  register(entry: CodeEntry): void {
    for (const name of [entry.code, ...(entry.aliases ?? [])]) {
      if (this.names.has(name)) throw new Error(`duplicate code or alias: ${name}`);
    }
    const keys = new Set<string>();
    for (const k of entry.pageKeys ?? []) {
      // Page keys: upper-case words of 1 to 8 letters, the reset key 0, or one symbol (row numbers are 1 to 9).
      const ok = /^(0|[A-Z]{1,8}|[^\s0-9])$/.test(k.key);
      if (!ok) throw new Error(`bad page key ${k.key} on ${entry.code}`);
      if (keys.has(k.key)) throw new Error(`duplicate page key ${k.key} on ${entry.code}`);
      keys.add(k.key);
    }
    this.byCode.set(entry.code, entry);
    for (const name of [entry.code, ...(entry.aliases ?? [])]) this.names.set(name, entry);
  }

  lookup(code: string): CodeEntry | undefined {
    return this.names.get(code.toUpperCase());
  }

  /** HELP source: sorted by scope then code. */
  all(): CodeEntry[] {
    const order: Record<Scope, number> = { security: 0, both: 1, global: 2 };
    return [...this.byCode.values()].sort((a, b) => order[a.scope] - order[b.scope] || a.code.localeCompare(b.code));
  }

  /** Security functions with a tab number, by tab. */
  tabs(): CodeEntry[] {
    return [...this.byCode.values()].filter((e) => e.tab !== undefined).sort((a, b) => (a.tab ?? 0) - (b.tab ?? 0));
  }

  isSecurityFunc(code: string): boolean {
    const e = this.lookup(code);
    return !!e && (e.scope === "security" || e.scope === "both");
  }
}

export const registry = new Registry();

export function register(entry: CodeEntry): void {
  registry.register(entry);
}

export function lookup(code: string): CodeEntry | undefined {
  return registry.lookup(code);
}

export function all(): CodeEntry[] {
  return registry.all();
}
