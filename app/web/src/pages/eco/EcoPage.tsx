// ECO: Economic Data (docs/spec/frontend/pages/ECO.md). Dashboards (ECO) and one series (ECO <SERIES>).
// Body types come from schema.gen.ts. The indicator rows and the observation points are untyped in the
// schema (Record<string, unknown>), so they stay PROPOSED here until the backend adds row models.
import { useState, type ReactNode } from "react";

import type { Val } from "../../api/val";
import { LineChart, Sparkline } from "../../charts";
import { DataTable, EmptyState, KeyHints, NumberedRow, Panel, UnavailableState, useDispatch, ValueCell, type Column, type Sort } from "../../design";
import type { PageProps } from "../../codes/registry";
import { count, date, price, pct, ratePct } from "../../format";
import { cssVar } from "../../theme/tokens";
import type { DashboardGroup, DashboardsBody, SeriesInfoBody, VintagesBody } from "../../api/schema.gen";
import { loadedState, signed, text, useLoaded } from "../shared/apiData";

export type EcoGroup = DashboardGroup;

export type EcoFormat = "pct" | "count" | "ratePct" | "price";

const ECO_FORMATS: readonly string[] = ["pct", "count", "ratePct", "price"];
const isEcoFormat = (f: string | null | undefined): f is EcoFormat => f != null && ECO_FORMATS.includes(f);

/** PROPOSED row shape: GET /api/econ/dashboards/{group} is untyped in schema.gen.ts. */
export interface IndicatorRow {
  series_id: string;
  title: string;
  format: EcoFormat;
  last: Val<string>;
  prev: Val<string>;
  chg: Val<string>;
  period: string;
  released_at: string;
  frequency: "D" | "W" | "M" | "Q" | "A";
  source: string;
  spark: [string, string][];
}

/** PROPOSED: GET /api/econ/series/{id}/observations is untyped in schema.gen.ts. */
export interface ObservationsBody {
  status?: string | null;
  reason?: string | null;
  points: [string, Val<string>][];
  vintage?: string;
}

const FORMATTERS: Record<EcoFormat, (s: string) => string> = { pct, count, ratePct, price };

/** Maps the value inside a Val with a formatter. Only ok or stale values are formatted (val.ts display). */
export function formatVal(v: Val<string>, f: (s: string) => string): Val<string> {
  return v.status === "ok" || v.status === "stale" ? { ...v, value: f(v.value) } : v;
}

export const TAB_LABELS = ["Inflation", "Labour", "Growth", "Energy", "Canada", "Markets"];

/** Rows 11-83 show first, then MORE adds 83 at a time (the page's MORE step, rows 11-93 in the spec). */
export const ROWS_PER_PAGE = 83;

const formatted = (v: Val<string>, f: (s: string) => string) => formatVal(v, f);

/** Indicator columns. Sorting uses the raw API value (`field`); the cell shows the formatted one (`render`). */
export function indicatorColumns(): Column<IndicatorRow>[] {
  const shownVal = (v: Val<string>, f: (s: string) => string) => {
    const x = formatted(v, f);
    return x.status === "ok" || x.status === "stale" ? x.value : "n/a";
  };
  return [
    { key: "title", label: "Series", field: (r) => text(r.title), format: (s) => s, align: "left", sortable: true, sortAs: "text", command: (r) => `ECO ${r.series_id}` },
    { key: "id", label: "ID", field: (r) => text(r.series_id), format: (s) => s, align: "right", sortable: true, sortAs: "text" },
    { key: "last", label: "Last", field: (r) => r.last, format: (s) => s, align: "right", render: (r) => shownVal(r.last, FORMATTERS[r.format]) },
    { key: "prev", label: "Prev", field: (r) => r.prev, format: (s) => s, align: "right", render: (r) => shownVal(r.prev, FORMATTERS[r.format]) },
    { key: "chg", label: "Chg", field: (r) => r.chg, format: (s) => s, align: "right", colour: "sign", sortable: true, sortAs: "decimal", render: (r) => shownVal(r.chg, signed(FORMATTERS[r.format])) },
    { key: "period", label: "Period", field: (r) => text(r.period), format: (s) => s, align: "right", sortable: true, sortAs: "text" },
    { key: "released", label: "Released", field: (r) => text(date(r.released_at)), format: (s) => s, align: "right", sortable: true, sortAs: "text" },
    { key: "freq", label: "Freq", field: (r) => text(r.frequency), format: (s) => s, align: "right", sortable: true, sortAs: "text" },
    { key: "source", label: "Source", field: (r) => text(r.source), format: (s) => s, align: "right", sortable: true, sortAs: "text" },
    {
      key: "trend",
      label: "Trend",
      field: (r) => (r.spark.length > 0 ? text("trend") : { status: "unavailable", reason: "no trend data" }),
      format: (s) => s,
      align: "left",
      render: (r) => <Sparkline points={r.spark.slice(-24)} ariaLabel={`${r.title} trend, last 24 points`} height={24} />,
    },
  ];
}

/** One group's indicators (rows 11-93 with MORE). */
export function IndicatorPanel({ group, rows, state, shown = ROWS_PER_PAGE }: { group: string; rows: IndicatorRow[]; state: ReturnType<typeof loadedState>; shown?: number }) {
  const [sort, setSort] = useState<Sort>({ key: "period", dir: "desc" });
  return (
    <Panel title={`${group} Indicators ▾`} menu={[{ label: "Show vintages column", command: "ECO" }]} state={state}>
      {state.kind === "default" && (
        <DataTable columns={indicatorColumns()} rows={rows} caption={`${group} indicators`} rowNumberStart={11} sort={sort} onSort={setSort} shown={shown} emptyMessage="No series in this group" />
      )}
    </Panel>
  );
}

/** A tab that dispatches its number as a command, as typing it would. */
function CmdTab({ command, current, children }: { command: string; current: boolean; children: ReactNode }) {
  const dispatch = useDispatch();
  return (
    <button
      type="button"
      data-cmd={command}
      aria-current={current ? "page" : undefined}
      onClick={() => dispatch(command)}
      style={{ background: "none", border: 0, font: "inherit", padding: "0 2px", cursor: "pointer", color: cssVar(current ? "text.value" : "text.label") }}
    >
      {children}
    </button>
  );
}

export function DashboardsView({ tab, groups, shown }: { tab: number; groups: EcoGroup[]; shown?: number }) {
  const group = groups[tab - 1];
  const rows = useLoaded<{ rows: IndicatorRow[]; as_of: string }>(["eco", "group", group?.key ?? ""], group ? `/api/econ/dashboards/${group.key}` : null, 60 * 60 * 1000);
  return (
    <>
      <nav aria-label="Economic groups" style={{ display: "flex", gap: "6px", padding: "4px 8px" }}>
        {TAB_LABELS.map((label, i) => (
          <CmdTab key={label} command={String(i + 1)} current={i + 1 === tab}>
            {`${i + 1}) ${label}`}
          </CmdTab>
        ))}
      </nav>
      {!group ? (
        <EmptyState message={`No group ${tab} in the dashboards`} />
      ) : (
        <IndicatorPanel group={group.label} state={loadedState(rows)} rows={rows.data?.kind === "ok" ? rows.data.data.rows : []} shown={shown} />
      )}
      <KeyHints hints={[{ key: "1-6", text: "groups", command: "ECO" }, { key: "11-93", text: "open a series", command: "ECO" }]} />
    </>
  );
}

const HOUR = 60 * 60 * 1000;

export function SeriesView({ id, range, transform, params = new URLSearchParams() }: { id: string; range: string; transform: string; params?: URLSearchParams }) {
  const enc = encodeURIComponent(id);
  const info = useLoaded<SeriesInfoBody>(["eco", "series", id], `/api/econ/series/${enc}`, HOUR);
  const obs = useLoaded<ObservationsBody>(
    ["eco", "obs", id, range, transform],
    `/api/econ/series/${enc}/observations?range=${range}&transform=${transform}`,
    HOUR,
  );
  const vints = useLoaded<VintagesBody>(["eco", "vint", id], `/api/econ/series/${enc}/vintages`, HOUR);

  if (info.data?.kind === "unavailable" && info.data.status === 404) return <EmptyState message={`No series ${id} in the registry`} />;
  const s = info.data?.kind === "ok" ? info.data.data : null;
  const fmt = s && isEcoFormat(s.format) ? FORMATTERS[s.format] : (x: string) => x;
  const points: [string, string][] =
    obs.data?.kind === "ok" ? obs.data.data.points.flatMap(([d, v]): [string, string][] => (v.status === "ok" || v.status === "stale" ? [[d, v.value]] : [])) : [];
  const vintageState =
    vints.data?.kind === "unavailable" && vints.data.status === 404 ? { kind: "empty" as const, message: "No vintages for this source" } : loadedState(vints);

  return (
    <>
      <p style={{ margin: "4px 8px", color: cssVar("text.label") }}>
        {s ? `${s.series_id} · ${s.title} · ${s.units} · ${s.frequency}` : id}
      </p>
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "0 8px" }}>
        <div style={{ flex: "3 1 640px" }}>
          <Panel title={`${id}${s ? ` · ${s.title}` : ""} ▾`} menu={[{ label: "Range: 1Y", command: "RANGE 1Y" }, { label: "Range: 5Y", command: "RANGE 5Y" }, { label: "Range: 10Y", command: "RANGE 10Y" }, { label: "Range: Max", command: "RANGE MAX" }, { label: "Transform: level / YoY % / MoM %", command: "ECO" }]} state={loadedState(obs)} chart>
            {obs.data?.kind === "ok" && (
              <LineChart
                key={params.get("z") ?? "0"}
                ariaLabel={`${id} chart`}
                height={260}
                series={[{ name: id, points, colourToken: "chart.s1" }]}
                xType="time"
                yFormat={fmt}
                state={points.length ? { kind: "default" } : { kind: "empty", message: "No observations in this range" }}
              />
            )}
            <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>
              Range {range} · Transform {transform}
            </p>
          </Panel>
          <Panel title="Observations ▾" state={loadedState(obs)}>
            {obs.data?.kind === "ok" && (
              <table>
                <tbody>
                  {obs.data.data.points
                    .slice()
                    .reverse()
                    .slice(0, 93)
                    .map(([d, v], i) => (
                      <NumberedRow key={d} n={21 + i} label={date(d)}>
                        <td>
                          <ValueCell value={formatVal(v, fmt)} format={(x) => x} />
                        </td>
                      </NumberedRow>
                    ))}
                </tbody>
              </table>
            )}
          </Panel>
        </div>
        <div style={{ flex: "2 1 320px" }}>
          <Panel title="Series Info ▾" menu={[{ label: "Open source page", command: "ECO" }]} state={loadedState(info)}>
            {s && (
              <table>
                <tbody>
                  <NumberedRow n={11} label="Title">
                    <td>{s.title}</td>
                  </NumberedRow>
                  <NumberedRow n={12} label="Units">
                    <td>{s.units}</td>
                  </NumberedRow>
                  <NumberedRow n={13} label="Frequency">
                    <td>{s.frequency}</td>
                  </NumberedRow>
                  <NumberedRow n={14} label="Seasonal adjustment">
                    <td>{s.seasonal_adjustment ?? "n/a"}</td>
                  </NumberedRow>
                  <NumberedRow n={15} label="Source">
                    <td>{s.source}</td>
                  </NumberedRow>
                  <NumberedRow n={16} label="Last updated">
                    <td>{s.last_updated ? date(s.last_updated) : "n/a"}</td>
                  </NumberedRow>
                  <NumberedRow n={17} label="Next release">
                    <td>{"not in the series route"}</td>
                  </NumberedRow>
                  <NumberedRow n={18} label="Notes">
                    <td>{s.notes ?? "n/a"}</td>
                  </NumberedRow>
                </tbody>
              </table>
            )}
          </Panel>
          <Panel title="Vintages (ALFRED) ▾" state={vintageState}>
            {vints.data?.kind === "ok" && (
              <ul>
                {vints.data.data.vintages.map((v) => (
                  <li key={v}>{date(v)}</li>
                ))}
              </ul>
            )}
          </Panel>
        </div>
      </div>
      <KeyHints hints={[{ key: "R", text: "range", command: "R" }, { key: "V", text: "vintage picker", command: "V" }, { key: "0", text: "reset zoom", command: "0" }]} />
    </>
  );
}

export function EcoPage({ route }: PageProps) {
  const query = new URLSearchParams(route.kind === "global" ? route.query : "");
  const series = route.kind === "global" ? route.arg : undefined;
  const tab = TAB_LABELS.findIndex((_, i) => String(i + 1) === query.get("tab")) + 1 || 1;
  const range = query.get("range") ?? "5Y";
  const transform = query.get("transform") ?? "level";
  // MORE adds one page per step; the query keeps one "x" per step (more=xx shows three pages).
  const shown = ROWS_PER_PAGE * ((query.get("more") ?? "").length + 1);
  const dashboards = useLoaded<DashboardsBody>(["eco", "dashboards"], series ? null : "/api/econ/dashboards", HOUR);
  if (series) return <SeriesView id={series} range={range} transform={transform} params={query} />;
  if (dashboards.data === undefined) return <p style={{ margin: "8px" }}>Loading…</p>;
  if (dashboards.data.kind === "unavailable") return <UnavailableState reason={dashboards.data.reason} />;
  return <DashboardsView tab={tab} groups={dashboards.data.data.groups} shown={shown} />;
}

export { FORMATTERS };
