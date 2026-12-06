import { forwardRef } from "react";

import type { Registry } from "../codes/registry";
import { url, type RouteCtx } from "../codes/route";
import { cssVar } from "../theme/tokens";
import type { HistoryEntry } from "./history";

export interface CommandLineProps {
  value: string;
  onChange: (v: string) => void;
  onKeyDown: (e: React.KeyboardEvent<HTMLInputElement>) => void;
  message: { text: string; kind: "error" | "info" } | null;
}

/** The only global navigation (D17). No placeholder, no autocomplete. */
export const CommandLine = forwardRef<HTMLInputElement, CommandLineProps>(function CommandLine(
  { value, onChange, onKeyDown, message },
  ref,
) {
  return (
    <div style={{ display: "flex", alignItems: "center", gap: "6px", padding: "2px 8px", borderBottom: `1px solid ${cssVar("border.divider")}` }}>
      <label htmlFor="cmdline" style={{ color: cssVar("text.label"), fontWeight: 700 }}>
        &gt;
      </label>
      <input
        id="cmdline"
        ref={ref}
        value={value}
        onChange={(e) => onChange(e.target.value)}
        onKeyDown={onKeyDown}
        autoComplete="off"
        spellCheck={false}
        aria-label="Terminal command line"
        style={{
          flex: 1,
          background: cssVar("bg.base"),
          color: cssVar("text.value"),
          border: 0,
          outline: "none",
          font: "inherit",
          fontSize: "15px",
          fontWeight: 500,
          textTransform: "uppercase",
        }}
      />
      <MessageArea message={message} />
    </div>
  );
});

export function MessageArea({ message }: { message: { text: string; kind: "error" | "info" } | null }) {
  return (
    <span role="status" aria-live="polite" style={{ color: cssVar(message?.kind === "error" ? "text.message" : "text.muted") }}>
      {message?.text ?? ""}
    </span>
  );
}

export interface Tab {
  number: string;
  label: string;
  route: RouteCtx;
}

/** Security tabs 1)-6) or SURF sub-tabs 3.1)-3.8). Real links; clicks dispatch the number. */
export function FunctionTabs({ tabs, active, label, onRun }: { tabs: Tab[]; active: string; label: string; onRun: (cmd: string) => void }) {
  return (
    <nav aria-label={label} style={{ display: "flex", gap: "2px", padding: "2px 8px", fontSize: "12px" }}>
      {tabs.map((t) => {
        const on = t.number === active;
        return (
          <a
            key={t.number}
            href={url(t.route)}
            data-cmd={t.number}
            aria-current={on ? "page" : undefined}
            onClick={(e) => {
              if (e.button !== 0 || e.metaKey || e.ctrlKey) return;
              e.preventDefault();
              onRun(t.number);
            }}
            style={{
              background: cssVar(on ? "bg.tabActive" : "bg.tab"),
              color: cssVar(on ? "text.value" : "text.secondary"),
              padding: "1px 12px",
              textDecoration: "none",
            }}
          >
            {t.number}) {t.label}
          </a>
        );
      })}
    </nav>
  );
}

/** Tabs for a security route: the six function tabs, and sub-tabs when the function has them. */
export function securityTabs(route: RouteCtx, reg: Registry): { tabs: Tab[]; subtabs: Tab[] } {
  if (route.kind !== "security") return { tabs: [], subtabs: [] };
  const tabs = reg.tabs().map((e) => ({
    number: String(e.tab),
    label: e.tabLabel ?? e.title,
    route: { kind: "security", sec: route.sec, func: e.code, query: "" } as RouteCtx,
  }));
  const fn = reg.lookup(route.func);
  const subtabs = (fn?.subtabs ?? []).map((s) => ({
    number: s.key,
    label: s.label,
    route: { kind: "security", sec: route.sec, func: route.func, sub: s.key, query: "" } as RouteCtx,
  }));
  return { tabs, subtabs };
}

export const STATUS_TEXT = "Enter runs · Esc clears, Esc again goes back · BACK goes back · a number opens that tab";

export function StatusBar({ hints, crumbs, onCrumb }: { hints: string[]; crumbs: HistoryEntry[]; onCrumb: (e: HistoryEntry) => void }) {
  return (
    <footer style={{ borderTop: `1px solid ${cssVar("border.divider")}`, fontSize: "11px", color: cssVar("text.muted"), padding: "2px 8px", display: "flex", gap: "14px" }}>
      <span>{STATUS_TEXT}</span>
      {hints.map((h) => (
        <span key={h}>{h}</span>
      ))}
      <nav aria-label="Recent pages" style={{ marginLeft: "auto" }}>
        {crumbs.map((c, i) => (
          <span key={`${i}-${c.label}`}>
            {i > 0 && " › "}
            <a
              href={url(c.route)}
              data-cmd={c.label}
              aria-current={i === crumbs.length - 1 ? "page" : undefined}
              onClick={(e) => {
                e.preventDefault();
                onCrumb(c);
              }}
              style={{ color: cssVar("text.label"), textDecoration: "none" }}
            >
              {c.label}
            </a>
          </span>
        ))}
      </nav>
    </footer>
  );
}
