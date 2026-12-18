import { LOCAL_KEY_EVENT } from "./events";
import { Suspense, useCallback, useEffect, useMemo, useRef, useState, type ReactNode } from "react";

import { registry as defaultRegistry, type Registry } from "../codes/registry";
import { afterLookup, lookingUp, resolve } from "../codes/resolve";
import { label, type Command, type RouteCtx } from "../codes/route";
import { CommandContext, EmptyState } from "../design";
import { cssVar, z } from "../theme/tokens";
import { HistoryModel } from "./history";
import { apiLookup, type Lookup } from "./lookup";
import { ShellContext, type ShellApi } from "./context";
import { CommandLine, FunctionTabs, securityTabs, StatusBar } from "./parts";
import { addRecall, createStore, recallAt, useStore } from "./store";
import { useSuggestions, type Suggestion } from "./suggest";
import { captureKey } from "./typeToFocus";
import { parseUrl } from "./urlparse";
import { PageBoundary } from "./PageBoundary";

export interface ShellProps {
  registry?: Registry;
  lookup?: Lookup;
  /** Chrome above the tabs (TitleBar, Subtitle, strips: #118). */
  header?: (route: RouteCtx) => ReactNode;
}

const hasWindow = typeof window !== "undefined";

/** Function tabs of a global page (PORT 1-4). Tab 1 is the bare route. */
function pageTabsOf(route: RouteCtx, entry: { code: string; pageTabs?: { n: number; label: string }[] }) {
  return (entry.pageTabs ?? []).map((t) => ({
    number: String(t.n),
    label: t.label,
    route: { kind: "global", code: entry.code, query: t.n === 1 ? "" : `tab=${t.n}`, arg: route.kind === "global" ? route.arg : undefined } as RouteCtx,
  }));
}

function initialRoute(reg: Registry) {
  if (!hasWindow) return parseUrl("/PORT", "", reg);
  return parseUrl(window.location.pathname, window.location.search, reg);
}

export function Shell({ registry = defaultRegistry, lookup = apiLookup, header }: ShellProps) {
  const model = useMemo(() => new HistoryModel(), []);
  const first = useMemo(() => initialRoute(registry), [registry]);
  const store = useMemo(
    () =>
      createStore({
        line: "",
        message: first.message ? { text: first.message, kind: "error" } : null,
        stack: [],
        idx: 0,
        route: first.route,
        recall: [],
        token: { present: false },
      }),
    [first],
  );
  const state = useStore(store, (s) => s);
  const input = useRef<HTMLInputElement>(null);
  const rows = useRef<Record<number, Command> | null>(null);
  const fields = useRef<number[] | null>(null);
  const exporter = useRef<(() => string) | null>(null);
  // Each command takes a number. A lookup result is applied only if no newer command ran after it started (#595).
  const commandSeq = useRef(0);
  const [recallPos, setRecallPos] = useState(-1);
  // Autocomplete: the highlighted match (-1 none) and the line the user closed the dropdown on with Escape.
  const [sug, setSug] = useState<{ line: string; idx: number }>({ line: "", idx: -1 });
  const sugIdx = sug.line === state.line ? sug.idx : -1;
  const [dismissed, setDismissed] = useState<string | null>(null);
  const suggestions = useSuggestions(state.line, registry, dismissed !== state.line);

  const sync = useCallback(() => store.set({ stack: [...model.stack], idx: model.idx, route: model.current?.route ?? store.get().route }), [model, store]);

  useEffect(() => {
    const op = model.init(first.route);
    if (hasWindow && op.op === "replace" && window.location.pathname !== "/") window.history.replaceState({ idx: op.idx }, "", op.url);
    sync();
    if (!hasWindow) return undefined;
    const onPop = (e: PopStateEvent) => {
      const parsed = parseUrl(window.location.pathname, window.location.search, registry);
      model.pop((e.state as { idx?: number } | null)?.idx, parsed.route);
      store.set({ message: null });
      sync();
    };
    window.addEventListener("popstate", onPop);
    return () => window.removeEventListener("popstate", onPop);
  }, [model, first, registry, store, sync]);

  const say = useCallback((text: string, kind: "error" | "info") => store.set({ message: { text, kind } }), [store]);

  const apply = useCallback(
    (command: Command): void => {
      commandSeq.current += 1;
      const go = (cmd: Command): void => {
      switch (cmd.kind) {
        case "nav": {
          const op = model.navigate(cmd.route);
          if (op.op === "push" && hasWindow) window.history.pushState({ idx: op.idx }, "", op.url);
          rows.current = null;
          store.set({ line: "", message: null });
          sync();
          input.current?.focus();
          return;
        }
        case "back": {
          const op = model.back();
          if (op.op === "message") say(op.message, "info");
          else if (hasWindow) window.history.back();
          store.set({ line: "" });
          return;
        }
        case "settings":
          return go({ kind: "nav", route: { kind: "global", code: "SET", query: "" } });
        case "export": {
          const entry = registry.lookup(model.current?.route.kind === "global" ? model.current.route.code : (model.current?.route.func ?? ""));
          if (!entry?.exportable || !exporter.current) return say("Nothing to export on this page", "info");
          return say(exporter.current(), "info");
        }
        case "row":
          return go(cmd.command);
        case "field": {
          // A field marked data-submit (the Book button, typed 7) runs its action; any other field takes focus.
          if (hasWindow) {
            const el = document.querySelector<HTMLElement>(`[data-field="${cmd.n}"]`);
            if (el && el.dataset.submit !== undefined) el.click();
            else el?.focus();
          }
          store.set({ line: "" });
          return;
        }
        case "local":
          store.set({ line: "" });
          // Page-local keys reach the page that registered them (see pages/security/common.ts usePageKey).
          if (hasWindow) window.dispatchEvent(new CustomEvent(LOCAL_KEY_EVENT, { detail: cmd.key }));
          return;
        case "lookup": {
          say(lookingUp(cmd.label), "info");
          const mine = commandSeq.current;
          void lookup(cmd.ticker, cmd.exch).then((r) => {
            if (mine === commandSeq.current) go(afterLookup(cmd, r));
          });
          return;
        }
        case "error":
        case "info":
          return say(cmd.message, cmd.kind);
      }
    };
      go(command);
    },
    [lookup, model, registry, say, store, sync],
  );

  const run = useCallback(
    (line: string) => {
      const cmd = resolve(line, { route: store.get().route, rows: rows.current ?? undefined, fields: fields.current ?? undefined }, registry);
      store.set({ recall: addRecall(store.get().recall, line) });
      setRecallPos(-1);
      if (cmd) apply(cmd);
    },
    [apply, registry, store],
  );

  // Type-to-focus: a printable key on the page body goes to the command line; "/" only focuses it.
  useEffect(() => {
    if (!hasWindow) return undefined;
    const onKey = (e: KeyboardEvent) => {
      const next = captureKey(e, store.get().line, () => input.current?.focus());
      if (next !== null) store.set({ line: next });
    };
    document.addEventListener("keydown", onKey);
    input.current?.focus();
    return () => document.removeEventListener("keydown", onKey);
  }, [store]);

  const pickSuggestion = (s: Suggestion) => {
    store.set({ line: s.fill });
    run(s.fill);
  };

  const onKeyDown = (e: React.KeyboardEvent<HTMLInputElement>) => {
    const { line, recall } = store.get();
    const picking = suggestions.length > 0 && line !== "";
    if (picking && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
      e.preventDefault();
      const n = suggestions.length;
      setSug((prev) => {
        const cur = prev.line === line ? prev.idx : -1;
        return { line, idx: e.key === "ArrowDown" ? (cur + 1) % n : (cur - 1 + n) % n };
      });
      return;
    }
    if (picking && sugIdx >= 0 && (e.key === "Enter" || e.key === "Tab")) {
      const pick = suggestions[sugIdx];
      if (pick) {
        e.preventDefault();
        if (e.key === "Tab") store.set({ line: pick.fill });
        else pickSuggestion(pick);
        return;
      }
    }
    if (picking && e.key === "Escape") {
      e.preventDefault();
      setDismissed(line);
      return;
    }
    if (e.key === "Enter") {
      e.preventDefault();
      run(line);
    } else if (e.key === "Escape") {
      e.preventDefault();
      if (line) store.set({ line: "", message: null });
      else apply({ kind: "back" });
    } else if (e.key === "ArrowUp" || e.key === "ArrowDown") {
      e.preventDefault();
      const pos = Math.max(-1, Math.min(recall.length - 1, recallPos + (e.key === "ArrowUp" ? 1 : -1)));
      setRecallPos(pos);
      store.set({ line: recallAt(recall, pos) });
    }
  };

  const route = state.route;
  const api: ShellApi = useMemo(
    () => ({
      run,
      go: (r) => apply({ kind: "nav", route: r }),
      route,
      setRows: (r) => {
        rows.current = r;
      },
      setExport: (fn) => {
        exporter.current = fn;
      },
      setFields: (f) => {
        fields.current = f;
      },
      setQuery: (q) => {
        const op = model.toggle(q);
        if (op.op === "replace" && hasWindow) window.history.replaceState({ idx: op.idx }, "", op.url);
        sync();
      },
    }),
    [apply, model, route, run, sync],
  );

  const entry = registry.lookup(route.kind === "global" ? route.code : route.func);
  const { tabs: secTabs, subtabs } = securityTabs(route, registry);
  const pageTabs = route.kind === "global" && entry?.pageTabs ? pageTabsOf(route, entry) : [];
  const tabs = route.kind === "global" ? pageTabs : secTabs;
  const active = route.kind === "security" ? String(entry?.tab ?? "") : (new URLSearchParams(route.query).get("tab") ?? "1");
  const Page = entry?.page;
  const crumbs = model.breadcrumb();

  return (
    <ShellContext.Provider value={api}>
      <CommandContext.Provider value={run}>
        <div className="terminal" data-testid="terminal">
          {/* The top of the page stays on screen while the content scrolls: command line,
              title, quote, function tabs. Tables stick their headers under it (--frozen-h). */}
          <FrozenTop>
            <CommandLine ref={input} value={state.line} onChange={(v) => store.set({ line: v })} onKeyDown={onKeyDown} message={state.message} suggestions={suggestions} active={sugIdx} onPick={pickSuggestion} />
            {header ? <PageBoundary resetKey={JSON.stringify(route)}>{header(route)}</PageBoundary> : null}
            {tabs.length > 0 && <FunctionTabs tabs={tabs} active={active} label="Function tabs" onRun={run} />}
            {subtabs.length > 0 && <FunctionTabs tabs={subtabs} active={route.kind === "security" ? (route.sub ?? "") : ""} label="Sub-tabs" onRun={run} />}
          </FrozenTop>
          <main>
            {Page ? (
              <PageBoundary resetKey={JSON.stringify(route)}>
                <Suspense fallback={null}>
                  <Page route={route} />
                </Suspense>
              </PageBoundary>
            ) : (
              <EmptyState message={`${label(route)}: page not built yet`} />
            )}
          </main>
          <StatusBar hints={(entry?.hints ?? []).map((h) => `${h.key} ${h.text}`)} crumbs={crumbs} onCrumb={(c) => apply({ kind: "nav", route: c.route })} />
        </div>
      </CommandContext.Provider>
    </ShellContext.Provider>
  );
}

/**
 * Keeps the top of the terminal on screen. It publishes its height as --frozen-h, which the
 * table headers use as their sticky offset, so a header always sits directly under it.
 */
function FrozenTop({ children }: { children: ReactNode }) {
  const ref = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return undefined;
    const set = () => document.documentElement.style.setProperty("--frozen-h", `${el.offsetHeight}px`);
    set();
    const ro = new ResizeObserver(set);
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return (
    <div ref={ref} data-testid="frozen-top" style={{ position: "sticky", top: 0, zIndex: z.sticky, background: cssVar("bg.base") }}>
      {children}
    </div>
  );
}
