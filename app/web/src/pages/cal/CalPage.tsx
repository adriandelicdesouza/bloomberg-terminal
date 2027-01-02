// CAL: Unified portfolio, security, and macro catalyst calendar (#775). Read-only.
// Response types come from schema.gen.ts (GET /api/markets/calendar).
// All date-difference and probability calculations happen in Python; the browser only displays and navigates.
import { useMemo, useState } from "react";

import type { CalendarEvent, CalendarResponse, CategoryStatus } from "../../api/schema.gen";
import type { Val } from "../../api/val";
import { registerAll } from "../../codes/codes";
import { registry, type PageProps, type Registry } from "../../codes/registry";
import { resolve } from "../../codes/resolve";
import type { Command, RouteCtx } from "../../codes/route";
import { DataTable, EmptyState, KeyHints, Panel, type Column, type MenuItem, type Sort } from "../../design";
import { date } from "../../format";
import { useExport, useRowNumbers } from "../../shell/context";
import { downloadCsv, exportFilename, toCsv, valCsv } from "../../shell/export";
import { cssVar } from "../../theme/tokens";
import { loadedState, text, useLoaded } from "../shared/apiData";

export type CalScope = "all" | "port" | "wl" | "macro";
export type CalWindow = "7d" | "30d" | "90d";
export type CalCategory = CalendarEvent["category"];
export type CalKindFilter = "all" | CalCategory;

const FIRST_ROW = 11;
export const ROWS_PER_PAGE = 83;
const FIVE_MIN = 5 * 60 * 1000;

const KIND_WORD_MAP: Record<string, CalKindFilter> = {
  ALL: "all",
  EXPIRY: "option_expiry",
  FOMC: "fomc",
  PRED: "pred",
  DIV: "dividend",
  FILING: "filing",
};

const CATEGORY_BADGE: Record<CalCategory, string> = {
  option_expiry: "EXPIRY",
  fomc: "FOMC",
  pred: "PRED",
  dividend: "DIV",
  filing: "FILING",
};

export const CAL_MENU: MenuItem[] = [
  { label: "Scope: all", command: "SCOPE ALL" },
  { label: "Scope: portfolio", command: "SCOPE PORT" },
  { label: "Scope: watchlist", command: "SCOPE WL" },
  { label: "Scope: macro", command: "SCOPE MACRO" },
  { label: "Window: 7d", command: "WINDOW 7D" },
  { label: "Window: 30d", command: "WINDOW 30D" },
  { label: "Window: 90d", command: "WINDOW 90D" },
  { label: "Type: all", command: "KIND ALL" },
  { label: "Type: option expiries", command: "KIND EXPIRY" },
  { label: "Type: FOMC", command: "KIND FOMC" },
  { label: "Type: prediction closes", command: "KIND PRED" },
  { label: "Type: dividends", command: "KIND DIV" },
  { label: "Type: SEC filings", command: "KIND FILING" },
];

export function parseCalRoute(route: RouteCtx): { scope: CalScope; window: CalWindow; kind: CalKindFilter; shown: number } {
  let scope: CalScope = "all";
  let window: CalWindow = "30d";
  let kind: CalKindFilter = "all";
  let shown = ROWS_PER_PAGE;

  if (route.kind === "global" && route.arg) {
    for (const tok of route.arg.trim().toUpperCase().split(/\s+/)) {
      if (tok === "ALL" || tok === "PORT" || tok === "WL" || tok === "MACRO") scope = tok.toLowerCase() as CalScope;
      else if (tok === "7D" || tok === "30D" || tok === "90D") window = tok.toLowerCase() as CalWindow;
    }
  }
  const q = new URLSearchParams(route.query);
  const qScope = q.get("scope")?.toUpperCase();
  if (qScope === "ALL" || qScope === "PORT" || qScope === "WL" || qScope === "MACRO") scope = qScope.toLowerCase() as CalScope;
  const qWin = q.get("window")?.toUpperCase();
  if (qWin === "7D" || qWin === "30D" || qWin === "90D") window = qWin.toLowerCase() as CalWindow;
  const qKind = q.get("kind")?.toUpperCase();
  if (qKind && qKind in KIND_WORD_MAP) kind = KIND_WORD_MAP[qKind] as CalKindFilter;
  const more = q.get("more")?.length ?? 0;
  if (more > 0) shown = ROWS_PER_PAGE * (1 + more);

  return { scope, window, kind, shown };
}

/** Format Python's precomputed integer days_to_event string without numeric conversion. */
export function formatDte(s: string): string {
  const trimmed = s.trim();
  if (trimmed === "0") return "TODAY";
  return trimmed.startsWith("-") ? `${trimmed}d` : `+${trimmed}d`;
}

export function filterCalendarEvents(events: CalendarEvent[], kind: CalKindFilter): CalendarEvent[] {
  if (kind === "all") return events;
  return events.filter((e) => e.category === kind);
}

export function calRowMap(events: CalendarEvent[], reg: Registry = registry): Record<number, Command> {
  if (!reg.lookup("PORT")) registerAll(reg);
  const out: Record<number, Command> = {};
  events.slice(0, ROWS_PER_PAGE).forEach((ev, i) => {
    const cmd = resolve(ev.target_command, { route: null }, reg);
    if (cmd && cmd.kind !== "error") out[FIRST_ROW + i] = cmd;
  });
  return out;
}

const okText = (value: string, source: string, asOf: string): Val<string> => ({
  status: "ok",
  value,
  source,
  as_of: asOf,
});

const COLUMNS: Column<CalendarEvent>[] = [
  {
    key: "event_date",
    label: "Date",
    field: (r) => okText(r.event_date, r.source, r.as_of),
    format: (s) => date(s),
    align: "left",
    sortable: true,
    sortAs: "text",
  },
  {
    key: "dte",
    label: "D-Day",
    field: (r) => okText(String(r.days_to_event), r.source, r.as_of),
    format: (s) => formatDte(s),
    align: "right",
    sortable: true,
    sortAs: "decimal",
  },
  {
    key: "category",
    label: "Type",
    field: (r) => text(CATEGORY_BADGE[r.category], r.source),
    format: (s) => s,
    align: "left",
    sortable: true,
    sortAs: "text",
  },
  {
    key: "symbol",
    label: "Symbol",
    field: (r) => text(r.symbol ?? "MACRO", r.source),
    format: (s) => s,
    align: "left",
    sortable: true,
    sortAs: "text",
    command: (r) => r.target_command,
  },
  {
    key: "title",
    label: "Catalyst",
    field: (r) => text(r.title, r.source),
    format: (s) => (s.length > 48 ? `${s.slice(0, 47)}…` : s),
    align: "left",
    sortable: true,
    sortAs: "text",
    tooltip: (r) => r.detail,
    command: (r) => r.target_command,
  },
  {
    key: "detail",
    label: "Detail",
    field: (r) => text(r.detail, r.source),
    format: (s) => (s.length > 68 ? `${s.slice(0, 67)}…` : s),
    align: "left",
    tooltip: (r) => r.detail,
  },
  {
    key: "confidence",
    label: "Status",
    field: (r) => text(r.confidence === "estimated" ? "ESTIMATED" : "CONFIRMED", r.source),
    format: (s) => s,
    align: "left",
    colour: "flag",
    flagColours: { CONFIRMED: "text.up", ESTIMATED: "text.warning" },
    sortable: true,
    sortAs: "text",
  },
  {
    key: "flags",
    label: "Flags",
    field: (r) => text(r.flags.join(" "), r.source),
    format: (s) => s || "—",
    align: "left",
    muted: true,
  },
  {
    key: "target",
    label: "Go",
    field: (r) => text(r.target_command, r.source),
    format: (s) => s,
    align: "right",
    command: (r) => r.target_command,
  },
  {
    key: "source",
    label: "Source",
    field: (r) => okText(r.source, r.source, r.as_of),
    format: (s) => s,
    align: "right",
    muted: true,
  },
];

export function CategoryStrip({ categories }: { categories: CategoryStatus[] }) {
  if (categories.length === 0) return null;
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px", padding: "4px 8px", borderBottom: `1px solid ${cssVar("border.divider")}` }}>
      {categories.map((c) => {
        const tone = c.status === "ok" ? "text.up" : c.status === "unavailable" ? "text.warning" : "text.muted";
        return (
          <span key={c.category} style={{ color: cssVar("text.secondary"), fontSize: "12px" }}>
            <span style={{ color: cssVar("text.label") }}>{c.label}:</span>{" "}
            <span style={{ color: cssVar(tone) }}>{c.status === "ok" ? `${c.count}` : c.reason ?? c.status}</span>
          </span>
        );
      })}
    </div>
  );
}

export function calendarCsv(events: CalendarEvent[]): string {
  const header = COLUMNS.map((c) => c.label);
  const rows = events.map((ev) => COLUMNS.map((c) => valCsv(c.field(ev))));
  return toCsv({ header, rows });
}

export function CalView({
  body,
  kind = "all",
  shown = ROWS_PER_PAGE,
}: {
  body: CalendarResponse;
  kind?: CalKindFilter;
  shown?: number;
}) {
  const [sort, setSort] = useState<Sort>({ key: "event_date", dir: "asc" });
  const visible = useMemo(() => filterCalendarEvents(body.events, kind), [body.events, kind]);
  const rowMap = useMemo(() => calRowMap(visible), [visible]);
  useRowNumbers(rowMap);

  useExport(() => {
    const name = exportFilename("CAL", body.as_of_date);
    downloadCsv(name, calendarCsv(visible));
    return `Exported ${visible.length} rows to ${name}`;
  });

  const emptyMessage =
    body.events.length === 0
      ? `No catalysts in ${body.window} window for scope ${body.scope}`
      : `No ${CATEGORY_BADGE[kind as CalCategory] ?? kind} catalysts in ${body.window} window`;

  return (
    <>
      <p style={{ margin: "4px 8px", color: cssVar("text.label") }}>
        CATALYST CALENDAR · SCOPE {body.scope.toUpperCase()} · WINDOW {body.window.toUpperCase()} ({date(body.window_start)}..{date(body.window_end)}) · AS OF {date(body.as_of_date)}
      </p>
      <Panel title={`Catalyst Calendar · ${body.scope.toUpperCase()} · ${body.window.toUpperCase()} ▾`} menu={CAL_MENU} state={{ kind: "default" }}>
        <CategoryStrip categories={body.categories} />
        {visible.length === 0 ? (
          <EmptyState message={emptyMessage} />
        ) : (
          <DataTable
            columns={COLUMNS}
            rows={visible}
            caption="Catalyst calendar"
            rowNumberStart={FIRST_ROW}
            sort={sort}
            onSort={setSort}
            shown={shown}
            emptyMessage={emptyMessage}
          />
        )}
      </Panel>
      <KeyHints
        hints={[
          { key: "SCOPE", text: "ALL / PORT / WL / MACRO", command: "SCOPE" },
          { key: "WINDOW", text: "7D / 30D / 90D", command: "WINDOW" },
          { key: "KIND", text: "category", command: "KIND" },
          { key: "11-93", text: "open target", command: "11" },
        ]}
      />
    </>
  );
}

export function CalPage({ route }: PageProps) {
  const { scope, window, kind, shown } = parseCalRoute(route);
  const q = useLoaded<CalendarResponse>(
    ["markets", "calendar", scope, window],
    `/api/markets/calendar?scope=${scope}&window=${window}`,
    FIVE_MIN,
  );
  const state = loadedState(q);
  if (state.kind !== "default") {
    return <Panel title={`Catalyst Calendar · ${scope.toUpperCase()} · ${window.toUpperCase()} ▾`} menu={CAL_MENU} state={state} />;
  }
  if (q.data?.kind !== "ok") return null;
  return <CalView body={q.data.data} kind={kind} shown={shown} />;
}

export default CalPage;
