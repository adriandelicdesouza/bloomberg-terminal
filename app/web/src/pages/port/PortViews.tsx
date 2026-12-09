// PORT tab 1: Holdings, Allocation and Holding Warnings (docs/spec/frontend/pages/PORT.md).
// Response shapes are Proposed in PORT.md (issue #112 owns /api/pf/*). Every value is a Val from the API.
import { toVal, type Val } from "../../api/val";
import { Banner, DataTable, NumberedRow, Panel, ValueCell, useDispatch, type Column, type MenuItem, type PanelState } from "../../design";
import { money, pct, pctChg, price, qty } from "../../format";
import { cssVar } from "../../theme/tokens";
import { asVal, missingVal } from "../shared/data";

export interface Holding {
  id: string;
  display_name: string;
  instrument_id: string;
  asset_class: string;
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
  link: string;
}

export interface HoldingsResponse {
  rows: Holding[];
  totals: { mv_usd: Val<string>; day_pnl_usd: Val<string>; total_pnl_usd: Val<string> };
  as_of: string;
}

export interface AllocRow {
  bucket: string;
  current_pct: Val<string>;
  target_pct: Val<string> | null;
  diff_pct: Val<string> | null;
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

// Only "group" is served by the legacy allocation endpoint; class and currency need data the ledger does not have.
export const ALLOC_BY = ["group"] as const;
export type AllocBy = (typeof ALLOC_BY)[number];

export function allocTitle(by: string): string {
  const label = by === "currency" ? "Currency" : by === "group" ? "Group" : "Class";
  return `Allocation by ${label} (%)`;
}

const holdingColumns: Column<Holding>[] = [
  { key: "name", label: "Security", field: (r) => asVal(r.display_name), format: (s) => s, align: "left", sortable: true, sortAs: "text", command: (r) => r.link },
  { key: "class", label: "Class", field: (r) => asVal(r.asset_class), format: (s) => s, sortable: true, sortAs: "text" },
  { key: "qty", label: "Qty", field: (r) => asVal(r.qty), format: qty, sortable: true },
  { key: "ccy", label: "Ccy", field: (r) => asVal(r.currency), format: (s) => s, sortable: true, sortAs: "text" },
  { key: "last", label: "Last", field: (r) => r.last, format: price },
  { key: "mv", label: "Mkt Val USD", field: (r) => r.mv_usd, format: (s) => money(s), sortable: true },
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
];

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

export function AllocationPanel({ state, data, by, menu = [] }: { state: PanelState; data?: AllocationResponse; by: string; menu?: MenuItem[] }) {
  const columns: Column<AllocRow>[] = [
    { key: "bucket", label: "Class", field: (r) => asVal(r.bucket), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
    { key: "current", label: "Curr", field: (r) => r.current_pct, format: (s) => pct(s) },
    { key: "target", label: "Target", field: (r) => r.target_pct ?? missingVal("no target set"), format: (s) => pct(s) },
    { key: "diff", label: "Diff", field: (r) => r.diff_pct ?? missingVal("no target set"), format: (s) => pctChg(s), colour: "sign" },
  ];
  return (
    <Panel title={`${allocTitle(by)} ▾`} state={state} menu={menu}>
      {data && (data.rows.length === 0 ? <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>No allocation yet</p> : <DataTable caption={allocTitle(by)} columns={columns} rows={data.rows} rowNumberStart={ALLOC_FIRST} emptyMessage="No allocation yet" />)}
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
