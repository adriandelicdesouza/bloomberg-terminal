// PORT tab 1: Holdings, Allocation and Holding Warnings (docs/spec/frontend/pages/PORT.md).
// Response shapes are Proposed in PORT.md (issue #112 owns /api/pf/*). Every value is a Val from the API.
import { useState } from "react";

import { toVal, type Val } from "../../api/val";
import { Banner, DataTable, NumberedRow, Panel, ValueCell, useDispatch, type Column, type MenuItem, type PanelState } from "../../design";
import { compareDecimal, ivPct, money, pct, pctChg, price, qty } from "../../format";
import { render } from "../../format/decimal";
import { cssVar } from "../../theme/tokens";
import { asVal, missingVal } from "../shared/data";
import { bucketBarLayout, pieLayout, type PieInput, type PieSlice, wedgePath } from "../../charts/pie";

export interface Holding {
  id: string;
  display_name: string;
  instrument_id: string;
  asset_class: string;
  coverage: string;
  subgroup: string;
  qty: string;
  currency: string;
  last: Val<string>;
  mv_usd: Val<string>;
  day_pnl_pct: Val<string>;
  total_pnl_pct: Val<string>;
  fv_gap_pct: Val<string>;
  tp: Val<string> | null;
  sl: Val<string> | null;
  near_sl: boolean;
  /** Option rows only: contract quote and risk fields. Null for non-options. */
  option?: OptionDetail | null;
  link: string;
}

export interface OptionDetail {
  bid: Val<string>;
  ask: Val<string>;
  iv: Val<string>;
  dte: Val<string>;
  /** Model Greeks (#745): per share; theta per day, vega per 1 vol point. */
  delta: Val<string>;
  gamma?: Val<string>;
  theta: Val<string>;
  vega?: Val<string>;
}

export interface HoldingsResponse {
  rows: Holding[];
  totals: { mv_usd: Val<string>; day_pnl_usd: Val<string>; total_pnl_usd: Val<string> };
  as_of: string;
  net_greeks?: NetGreeks;
}

export interface NetGreeksRow {
  underlying: string;
  delta_shares: string;
  delta_usd: string;
  theta_usd_day: string;
  vega_usd_per_vol_pt: string;
}

export interface NetGreeks {
  rows: NetGreeksRow[];
  models: string[];
  excluded: string[];
  note: string;
}

export interface AllocMember {
  display_name: string;
  instrument_id: string;
  link: string;
  mv_usd: Val<string>;
  pct: Val<string>;
}

export interface AllocRow {
  bucket: string;
  current_pct: Val<string>;
  /** Group market value, when the API supplies it. Not sent yet, so the legend shows n/a. */
  mv_usd?: Val<string>;
  target_pct: Val<string> | null;
  diff_pct: Val<string> | null;
  /** The holdings in this bucket, largest first, for drilldown. */
  members?: AllocMember[];
}

export interface AllocationResponse {
  rows: AllocRow[];
  as_of: string;
}

export interface Warning {
  id: string;
  instrument_id: string | null;
  severity: "high" | "info";
  message: string;
  link: string | null;
}

export interface WarningsResponse {
  rows: Warning[];
  notify_outbound_enabled: boolean;
}

export const HOLDINGS_FIRST = 11;
export const ALLOC_FIRST = 41;
export const WARN_FIRST = 51;

const orDash = (v: Val<string> | null): string => (v && v.status === "ok" ? price(v.value) : "—");

// group = coverage (asset class); coverage and subgroup (sector, from yfinance) are served by /api/pf/allocation.
export const ALLOC_BY = ["group", "coverage", "subgroup"] as const;
export type AllocBy = (typeof ALLOC_BY)[number];

export function allocTitle(by: string): string {
  const label = by === "currency" ? "Currency" : by === "coverage" ? "Coverage" : by === "subgroup" ? "Subgroup" : by === "group" ? "Group" : "Class";
  return `Allocation by ${label} (%)`;
}

/** An option field for a holding; non-option rows report unavailable, never zero. */
function optionField(r: Holding, key: keyof OptionDetail): Val<string> {
  return r.option?.[key] ?? { status: "unavailable", reason: "not an option" };
}

/** Badge for where an option's Greeks came from: "model_crr", "model_bsm", or "n/a". */
export function modelBadge(r: Holding): string {
  const d = r.option?.delta as (Val<string> & { model?: string }) | undefined;
  return d && d.status === "ok" && d.model ? d.model : "n/a";
}

const holdingColumns: Column<Holding>[] = [
  { key: "name", label: "Security", field: (r) => asVal(r.display_name), format: (s) => s, align: "left", sortable: true, sortAs: "text", command: (r) => r.link },
  { key: "class", label: "Class", field: (r) => asVal(r.asset_class), format: (s) => s, sortable: true, sortAs: "text" },
  { key: "subgroup", label: "Subgroup", field: (r) => asVal(r.subgroup), format: (s) => s, sortable: true, sortAs: "text" },
  { key: "qty", label: "Qty", field: (r) => asVal(r.qty), format: qty, sortable: true },
  { key: "ccy", label: "Ccy", field: (r) => asVal(r.currency), format: (s) => s, sortable: true, sortAs: "text" },
  { key: "last", label: "Last", field: (r) => r.last, format: price },
  { key: "mv", label: "Mkt Val USD", field: (r) => r.mv_usd, format: (s) => money(s), sortable: true },
  { key: "bid", label: "Bid", field: (r) => optionField(r, "bid"), format: price },
  { key: "ask", label: "Ask", field: (r) => optionField(r, "ask"), format: price },
  { key: "iv", label: "IV", field: (r) => optionField(r, "iv"), format: (s) => ivPct(s) },
  { key: "dte", label: "DTE", field: (r) => optionField(r, "dte"), format: (s) => s },
  { key: "delta", label: "Delta", field: (r) => optionField(r, "delta"), format: (s) => render(s, { dp: 3 }) },
  { key: "gamma", label: "Gamma", field: (r) => optionField(r, "gamma"), format: (s) => render(s, { dp: 4 }) },
  { key: "theta", label: "Theta", field: (r) => optionField(r, "theta"), format: (s) => render(s, { dp: 3 }) },
  { key: "vega", label: "Vega", field: (r) => optionField(r, "vega"), format: (s) => render(s, { dp: 3 }) },
  { key: "gmodel", label: "Greeks", field: (r) => asVal(modelBadge(r)), format: (s) => s },
  { key: "day", label: "Day P&L", field: (r) => r.day_pnl_pct, format: pctChg, colour: "sign", sortable: true },
  { key: "tot", label: "Tot P&L", field: (r) => r.total_pnl_pct, format: pctChg, colour: "sign", sortable: true },
  { key: "fv", label: "FV Gap", field: (r) => r.fv_gap_pct, format: pctChg, sortable: true },
  {
    key: "tpsl",
    label: "TP / SL",
    field: (r) => asVal(`${orDash(r.tp)}/${orDash(r.sl)}`),
    format: (s) => s,
    command: () => "TRD",
  },
  {
    key: "sell",
    label: "Sell",
    field: () => asVal("Sell"),
    format: (s) => s,
    command: (r) => sellCommand(r),
  },
];

/**
 * One-click Sell/Close: opens TRD with SELL, the instrument, the full held long and the
 * latest mark as the suggested price. Shorts and holdings without a plain positive quantity
 * get no action (cover-from-PORT is not built yet).
 */
export function sellCommand(r: Holding): string {
  if (compareDecimal(r.qty, "0") <= 0) return "TRD";
  const last = toVal(r.last);
  const params = new URLSearchParams({ side: "SELL", instrument: r.link, qty: r.qty });
  if (last.status === "ok") params.set("price", last.value);
  return `TRD?${params.toString()}`;
}

/** Totals footer: values from the API's totals, formatted only when ok. */
function TotalsLine({ totals, excluded }: { totals: HoldingsResponse["totals"]; excluded: number }) {
  return (
    <div style={{ padding: "2px 8px", display: "flex", gap: "16px", flexWrap: "wrap" }}>
      <span style={{ color: cssVar("text.label") }}>Total</span>
      <ValueCell value={totals.mv_usd} format={(s) => money(s)} />
      <ValueCell value={totals.day_pnl_usd} format={(s) => money(s)} colour="sign" />
      <ValueCell value={totals.total_pnl_usd} format={(s) => money(s)} colour="sign" />
      {excluded > 0 && <span style={{ color: cssVar("text.muted") }}>Total excludes {excluded} holdings without a price</span>}
    </div>
  );
}

export const GROUP_BY = ["class", "currency", "none"] as const;
export type GroupBy = (typeof GROUP_BY)[number];

export function HoldingsPanel({
  state,
  data,
  menu = [],
  group = "none",
  closed = false,
}: {
  state: PanelState;
  data?: HoldingsResponse;
  menu?: MenuItem[];
  group?: GroupBy;
  closed?: boolean;
}) {
  const excluded = data ? data.rows.filter((r) => toVal(r.last).status === "unavailable" || toVal(r.last).status === "warming_up").length : 0;
  return (
    <Panel title="Holdings - Based on Ledger ▾" state={state} flex="999 1 700px" menu={menu}>
      {data && (
        <>
          {/* The holdings route is not built yet, so grouping and closed positions are stated, not applied. */}
          <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>
            Group by {group} · {closed ? "closed positions shown" : "closed positions hidden"}
          </p>
          {data.rows.length === 0 ? (
            <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>No positions · type TRD to book a trade</p>
          ) : (
            <DataTable
              caption="Holdings"
              columns={holdingColumns}
              rows={data.rows}
              rowNumberStart={HOLDINGS_FIRST}
              sort={{ key: "mv", dir: "desc" }}
              emptyMessage="No positions · type TRD to book a trade"
            />
          )}
          <TotalsLine totals={data.totals} excluded={excluded} />
        </>
      )}
    </Panel>
  );
}

/**
 * Holdings inside each bucket as one stacked bar per group, subgroup or coverage bucket. Each
 * segment is one holding, sized by its share of the bucket. The names and percentages are listed
 * as text under each bar.
 */
function BucketHoldings({ rows }: { rows: AllocRow[] }) {
  return (
    <div style={{ display: "grid", gap: "8px", margin: "6px 8px" }} aria-label="Holdings by bucket">
      {rows.map((r) => {
        const layout = bucketBarLayout(r.members ?? [], r.current_pct);
        return (
          <div key={r.bucket} style={{ display: "grid", gap: "2px" }}>
            <div style={{ fontSize: "12px", color: cssVar("text.label") }}>
              {r.bucket} <span style={{ color: cssVar("text.value") }}>{r.current_pct.status === "ok" ? pct(r.current_pct.value) : "n/a"}</span>
            </div>
            {layout.segments.length === 0 ? (
              <div style={{ fontSize: "12px", color: cssVar("text.muted") }}>No holdings with a value</div>
            ) : (
              <div role="img" aria-label={`Holdings in ${r.bucket}`} style={{ display: "flex", height: "14px", width: "100%", background: cssVar("bg.tableHeader"), overflow: "hidden" }}>
                {layout.segments.map((s) => (
                  <div key={s.name} title={`${s.name} ${pct(s.pct)}`} style={{ width: s.width, background: cssVar(s.colour), borderRight: `1px solid ${cssVar("bg.base")}`, flex: "0 0 auto" }} />
                ))}
              </div>
            )}
            {layout.segments.length > 0 && (
              <div style={{ fontSize: "12px", color: cssVar("text.value"), display: "flex", flexWrap: "wrap", gap: "4px 12px" }}>
                {layout.segments.map((s) => (
                  <span key={s.name} style={{ whiteSpace: "nowrap" }}>
                    <span aria-hidden="true" style={{ display: "inline-block", width: "8px", height: "8px", background: cssVar(s.colour), marginRight: "4px" }} />
                    {s.name} {pct(s.pct)}
                  </span>
                ))}
              </div>
            )}
            {layout.skipped.length > 0 && <div style={{ fontSize: "12px", color: cssVar("text.muted") }}>No value for: {layout.skipped.join(", ")}</div>}
          </div>
        );
      })}
    </div>
  );
}

/**
 * Pie of one allocation level with a legend (name, percentage, value). The table stays as the
 * text alternative. When `onPick` is given, a slice or legend row drills into that name.
 */
function AllocPie({ label, items, onPick }: { label: string; items: PieInput[]; onPick?: (name: string) => void }) {
  const layout = pieLayout(items);
  const cx = 80;
  const cy = 80;
  const r = 72;
  const slice = (s: PieSlice) =>
    onPick ? (
      <button type="button" onClick={() => onPick(s.bucket)} aria-label={`Drill into ${s.bucket}`} style={{ all: "unset", cursor: "pointer", display: "flex", gap: "8px", alignItems: "center", whiteSpace: "nowrap" }}>
        {legendRow(s)}
      </button>
    ) : (
      legendRow(s)
    );
  const legendRow = (s: PieSlice) => (
    <>
      <span aria-hidden="true" style={{ width: "10px", height: "10px", background: cssVar(s.colour), display: "inline-block" }} />
      <span style={{ color: cssVar("text.value") }}>{s.bucket}</span>
      <span style={{ color: cssVar("text.value") }}>{pct(s.pct)}</span>
      <span style={{ color: cssVar("text.muted") }}>{s.value === null ? "value n/a" : money(s.value)}</span>
    </>
  );
  return (
    <div style={{ display: "flex", gap: "16px", flexWrap: "wrap", alignItems: "center", margin: "6px 8px" }}>
      {layout.slices.length > 0 && (
        <svg role="img" aria-label={`${label} pie chart`} viewBox="0 0 160 160" width="160" height="160" style={{ flex: "0 0 auto" }}>
          {layout.slices.map((s) => (
            <path
              key={s.bucket}
              d={wedgePath(cx, cy, r, s.start, s.end)}
              fill={cssVar(s.colour)}
              stroke={cssVar("bg.base")}
              strokeWidth={1}
              onClick={onPick ? () => onPick(s.bucket) : undefined}
              style={onPick ? { cursor: "pointer" } : undefined}
            />
          ))}
        </svg>
      )}
      <ul style={{ listStyle: "none", margin: 0, padding: 0, fontSize: "12px" }}>
        {layout.slices.map((s) => (
          <li key={s.bucket} style={{ display: "flex", gap: "8px", alignItems: "center", whiteSpace: "nowrap" }}>
            {slice(s)}
          </li>
        ))}
      </ul>
      {layout.skipped.length > 0 && (
        <p style={{ color: cssVar("text.muted"), margin: 0, fontSize: "12px", flexBasis: "100%" }}>
          Not in the pie, no value available: {layout.skipped.join(", ")}
        </p>
      )}
    </div>
  );
}

/** Target % cell: type a number 0-100 and press Enter or leave the field; empty clears the target. */
function TargetInput({ row, onSet }: { row: AllocRow; onSet: (bucket: string, pct: string | null) => void }) {
  const current = row.target_pct && row.target_pct.status === "ok" ? row.target_pct.value : "";
  const commit = (raw: string) => {
    const v = raw.trim();
    if (v === current) return;
    if (v !== "" && !/^\d{1,3}(\.\d{1,2})?$/.test(v)) return;
    if (v !== "" && compareDecimal(v, "100") > 0) return;
    onSet(row.bucket, v === "" ? null : v);
  };
  return (
    <input
      aria-label={`Target % for ${row.bucket}`}
      defaultValue={current}
      inputMode="decimal"
      size={5}
      placeholder="—"
      style={{ font: "inherit", textAlign: "right", width: "5em" }}
      onBlur={(e) => commit(e.target.value)}
      onKeyDown={(e) => {
        if (e.key === "Enter") commit((e.target as HTMLInputElement).value);
      }}
    />
  );
}

export function AllocationPanel({
  state,
  data,
  by,
  menu = [],
  onSetTarget,
}: {
  state: PanelState;
  data?: AllocationResponse;
  by: string;
  menu?: MenuItem[];
  onSetTarget?: (bucket: string, pct: string | null) => void;
}) {
  const [picked, setPicked] = useState<string | null>(null);
  // The pie follows the drilldown: null shows the buckets, a bucket name shows its holdings.
  const [drilled, setDrilled] = useState<string | null>(null);
  const columns: Column<AllocRow>[] = [
    { key: "bucket", label: "Class", field: (r) => asVal(r.bucket), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
    { key: "current", label: "Curr", field: (r) => r.current_pct, format: (s) => pct(s) },
    onSetTarget
      ? { key: "target", label: "Target %", field: (r) => asVal(r.target_pct && r.target_pct.status === "ok" ? r.target_pct.value : ""), format: (s) => s, render: (r) => <TargetInput key={`${r.bucket}:${r.target_pct && r.target_pct.status === "ok" ? r.target_pct.value : ""}`} row={r} onSet={onSetTarget} /> }
      : { key: "target", label: "Target", field: (r) => r.target_pct ?? missingVal("no target set"), format: (s) => pct(s) },
    { key: "diff", label: "Diff %", field: (r) => r.diff_pct ?? missingVal("no target set"), format: (s) => pctChg(s), colour: "sign" },
  ];
  const memberColumns: Column<AllocMember>[] = [
    { key: "name", label: "Security", field: (r) => asVal(r.display_name), format: (s) => s, align: "left", command: (r) => r.link },
    { key: "mv", label: "Mkt Val USD", field: (r) => r.mv_usd, format: (s) => money(s) },
    { key: "pct", label: "Share", field: (r) => r.pct, format: (s) => pct(s) },
  ];
  const rows = data?.rows ?? [];
  // Drilldown: the selected bucket (default the largest) and its holdings.
  const chosen = rows.find((r) => r.bucket === picked) ?? rows[0];
  const drillInto = (name: string) => {
    setPicked(name);
    setDrilled(name);
  };
  const drilledRow = drilled === null ? undefined : rows.find((r) => r.bucket === drilled);
  // "All groups", "All coverage", "All subgroups": the plural noun for the current view.
  const allLabel = `All ${by === "coverage" ? "coverage" : by === "subgroup" ? "subgroups" : "groups"}`;
  const pieItems: PieInput[] =
    drilledRow === undefined
      ? rows
      : (drilledRow.members ?? []).map((m) => ({ bucket: m.display_name, current_pct: m.pct, mv_usd: m.mv_usd }));
  return (
    <Panel title={`${allocTitle(by)} ▾`} state={state} menu={menu}>
      {data && rows.length > 0 && (
        <div style={{ margin: "0 8px" }}>
          <div style={{ display: "flex", gap: "8px", alignItems: "center", fontSize: "12px", color: cssVar("text.label") }}>
            <span>{drilledRow === undefined ? allLabel : `Holdings in ${drilledRow.bucket}`}</span>
            {drilledRow !== undefined && (
              <button type="button" onClick={() => setDrilled(null)} style={{ font: "inherit" }}>
                {allLabel}
              </button>
            )}
          </div>
          <AllocPie
            label={drilledRow === undefined ? allocTitle(by) : `Holdings in ${drilledRow.bucket}`}
            items={pieItems}
            onPick={drilledRow === undefined ? drillInto : undefined}
          />
        </div>
      )}
      {data && rows.length > 0 && <BucketHoldings rows={rows} />}
      {data && (rows.length === 0 ? <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>No allocation yet</p> : <DataTable caption={allocTitle(by)} columns={columns} rows={rows} rowNumberStart={ALLOC_FIRST} emptyMessage="No allocation yet" />)}
      {data && chosen && (
        <div style={{ margin: "6px 8px 2px", display: "grid", gap: "4px" }}>
          <label style={{ fontSize: "12px", color: cssVar("text.label") }}>
            Holdings in{" "}
            <select aria-label="Drilldown bucket" value={chosen.bucket} onChange={(e) => drillInto(e.target.value)} style={{ font: "inherit" }}>
              {rows.map((r) => (
                <option key={r.bucket} value={r.bucket}>
                  {r.bucket}
                </option>
              ))}
            </select>
          </label>
          {(chosen.members ?? []).length === 0 ? (
            <p style={{ color: cssVar("text.muted"), margin: 0 }}>No holdings</p>
          ) : (
            <DataTable caption={`Holdings in ${chosen.bucket}`} columns={memberColumns} rows={chosen.members ?? []} emptyMessage="No holdings" />
          )}
        </div>
      )}
    </Panel>
  );
}

export function WarningsPanel({ state, data }: { state: PanelState; data?: WarningsResponse }) {
  const dispatch = useDispatch();
  return (
    <Panel title="Holding Warnings ▾" state={state}>
      {data && (
        <table style={{ borderCollapse: "collapse", width: "100%" }}>
          <caption className="sr-only">Holding warnings</caption>
          <tbody>
            {data.rows.map((w, i) => (
              <NumberedRow key={w.id} n={WARN_FIRST + i} label={w.message}>
                <td style={{ padding: "1px 8px", color: cssVar(w.severity === "high" ? "text.message" : "text.value") }}>
                  {w.link && (
                    <button type="button" data-cmd={w.link} onClick={() => dispatch(w.link as string)} style={{ background: "none", border: 0, color: "inherit", font: "inherit", padding: 0, cursor: "pointer" }}>
                      open
                    </button>
                  )}
                </td>
              </NumberedRow>
            ))}
          </tbody>
        </table>
      )}
      {data && !data.notify_outbound_enabled && <Banner text="Notifications paused (development)" />}
    </Panel>
  );
}
