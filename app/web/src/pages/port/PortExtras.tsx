// PORT tabs 3-4 (#226, FQ9(b)): History (NAV), Checks. Tab 2 (Statistics) is PortStats.tsx.
// The routes are Proposed in PORT.md and owned by #112. A 404 shows "API route not available yet".
import { useQuery } from "@tanstack/react-query";

import type { ChecksResponse, HistoryResponse } from "../../api/schema.gen";
import { getJson } from "../../api/client";
import { LineChart } from "../../charts";
import { fromWire } from "../../api/val";
import { DataTable, Panel, type Column, type PanelState } from "../../design";
import { money } from "../../format";
import { useQueryParam } from "../../shell/context";
import { cssVar } from "../../theme/tokens";
import { asVal, queryState } from "../shared/data";
import type { NetGreeks, NetGreeksRow } from "./PortViews";

const REFRESH_MS = 60_000;

function Empty({ text }: { text: string }) {
  return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>{text}</p>;
}

export interface ActivityRow {
  id: string;
  date: string;
  type: "trade" | "cash";
  kind: string;
  symbol: string | null;
  quantity: string | null;
  price: string | null;
  currency: string;
  amount: string;
}

export interface ActivityResponse {
  status: string;
  rows: ActivityRow[];
  as_of: string;
}

/** Start date for a range name, from today in UTC. "all" has no start. */
export function rangeStart(range: string, today: Date): string | null {
  const days: Record<string, number> = { "1m": 30, "3m": 91, "6m": 182, "1y": 365 };
  if (range === "ytd") return `${today.getUTCFullYear()}-01-01`;
  const d = days[range];
  if (d === undefined) return null;
  return new Date(today.getTime() - d * 86_400_000).toISOString().slice(0, 10);
}

export const HISTORY_RANGES = ["1m", "3m", "6m", "ytd", "1y", "all"] as const;

export function NavChartPanel({ state, data }: { state: PanelState; data?: HistoryResponse }) {
  const rows = data?.rows ?? [];
  return (
    <Panel title="NAV and performance ▾" state={state} chart>
      {data && rows.length > 1 && (
        <LineChart
          ariaLabel="NAV history"
          height={240}
          xType="time"
          yName="NAV USD"
          yFormat={(v) => money(v)}
          series={[{ name: "NAV USD", points: rows.map((r) => [r.date, fromWire(r.nav_usd).status === "ok" ? (fromWire(r.nav_usd) as { value: string }).value : ""] as [string, string]).filter((p) => p[1] !== ""), colourToken: "chart.s1", width: 2 }]}
        />
      )}
      {data && rows.length > 1 && <PerformanceLine rows={rows} />}
      {data && rows.length <= 1 && <Empty text="Fewer than two NAV days in this range, so there is no chart" />}
    </Panel>
  );
}

/** Change in NAV over the range. NAV includes deposits, so this is a NAV change, not a return. */
function PerformanceLine({ rows }: { rows: HistoryResponse["rows"] }) {
  const a = rows[0];
  const b = rows[rows.length - 1];
  if (!a || !b) return null;
  const first = fromWire(a.nav_usd);
  const last = fromWire(b.nav_usd);
  if (first.status !== "ok" || last.status !== "ok") return null;
  return (
    <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>
      NAV {money(first.value)} on {a.date} to {money(last.value)} on {b.date}. Deposits and withdrawals are included, see Stats for time-weighted returns.
    </p>
  );
}

export function ActivityPanel({ state, data }: { state: PanelState; data?: ActivityResponse }) {
  const columns: Column<ActivityRow>[] = [
    { key: "date", label: "Date", field: (r) => asVal(r.date), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
    { key: "type", label: "Type", field: (r) => asVal(r.type === "trade" ? "Trade" : "Cash"), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
    { key: "what", label: "Detail", field: (r) => asVal(r.type === "trade" ? `${r.kind.toUpperCase()} ${r.symbol ?? ""}` : r.kind), format: (s) => s, align: "left" },
    { key: "qty", label: "Qty", field: (r) => asVal(r.quantity ?? ""), format: (s) => (s === "" ? "—" : s) },
    { key: "price", label: "Price", field: (r) => asVal(r.price ?? ""), format: (s) => (s === "" ? "—" : s) },
    { key: "ccy", label: "Ccy", field: (r) => asVal(r.currency), format: (s) => s },
    { key: "amount", label: "Amount", field: (r) => asVal(r.amount), format: (s) => money(s), colour: "sign", sortable: true },
  ];
  return (
    <Panel title="Transactions and cash flows ▾" state={state}>
      {data && (data.rows.length === 0 ? <Empty text="No transactions or cash flows in this range" /> : <DataTable caption="Transactions and cash flows" columns={columns} rows={data.rows} sort={{ key: "date", dir: "desc" }} emptyMessage="None" />)}
    </Panel>
  );
}

export function HistoryPanel({ state, data }: { state: PanelState; data?: HistoryResponse }) {
  const columns: Column<HistoryResponse["rows"][number]>[] = [
    { key: "date", label: "Date", field: (r) => asVal(r.date), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
    { key: "nav", label: "NAV USD", field: (r) => fromWire(r.nav_usd), format: (s) => money(s), sortable: true },
    { key: "day", label: "Day P&L USD", field: (r) => fromWire(r.day_pnl_usd), format: (s) => money(s), colour: "sign" },
  ];
  return (
    <Panel title="NAV History ▾" state={state}>
      {data && (data.rows.length === 0 ? <Empty text="No NAV history yet" /> : <DataTable caption="NAV history" columns={columns} rows={data.rows} sort={{ key: "date", dir: "desc" }} emptyMessage="No NAV history yet" />)}
    </Panel>
  );
}

export function ChecksPanel({ state, data }: { state: PanelState; data?: ChecksResponse }) {
  const columns: Column<ChecksResponse["rows"][number]>[] = [
    { key: "check", label: "Check", field: (r) => asVal(r.check), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
    { key: "status", label: "Status", field: (r) => asVal(r.status), format: (s) => s.toUpperCase(), colour: "flag", flagColours: { pass: "text.up", warn: "text.warning", fail: "text.down", na: "text.muted" } },
    { key: "message", label: "Detail", field: (r) => asVal(r.message), format: (s) => s, align: "left" },
  ];
  return (
    <Panel title="Checks ▾" state={state}>
      {data && (data.rows.length === 0 ? <Empty text="No checks have run yet" /> : <DataTable caption="Portfolio checks" columns={columns} rows={data.rows} emptyMessage="No checks" />)}
    </Panel>
  );
}

export function HistoryTab() {
  const [range, setRange] = useQueryParam("range", "1y");
  const start = rangeStart(range, new Date());
  const qs = start ? `?start=${start}&limit=3650` : "?limit=3650";
  const history = useQuery({ queryKey: ["pf", "history", range], queryFn: () => getJson<HistoryResponse>(`/api/pf/history${qs}`), refetchInterval: REFRESH_MS });
  const activity = useQuery({ queryKey: ["pf", "activity", range], queryFn: () => getJson<ActivityResponse>(`/api/pf/activity${start ? `?start=${start}` : ""}`), refetchInterval: REFRESH_MS });
  return (
    <div style={{ padding: "8px", display: "grid", gap: "8px" }}>
      <label style={{ color: cssVar("text.label"), fontSize: "12px" }}>
        Range{" "}
        <select aria-label="History range" value={range} onChange={(e) => setRange(e.target.value)} style={{ font: "inherit" }}>
          {HISTORY_RANGES.map((r) => (
            <option key={r} value={r}>
              {r}
            </option>
          ))}
        </select>
      </label>
      <NavChartPanel state={queryState(history)} data={history.data} />
      <HistoryPanel state={queryState(history)} data={history.data} />
      <ActivityPanel state={queryState(activity)} data={activity.data} />
    </div>
  );
}

export function ChecksTab() {
  const checks = useQuery({ queryKey: ["pf", "checks"], queryFn: () => getJson<ChecksResponse>("/api/pf/checks"), refetchInterval: REFRESH_MS });
  return (
    <div style={{ padding: "8px" }}>
      <ChecksPanel state={queryState(checks)} data={checks.data} />
    </div>
  );
}

/** Net Greek rollup per underlying across equity and option lots (#745). Model values, not vendor Greeks. */
export function NetGreeksPanel({ state, data }: { state: PanelState; data?: NetGreeks }) {
  const columns: Column<NetGreeksRow>[] = [
    { key: "und", label: "Underlying", field: (r) => asVal(r.underlying), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
    { key: "sh", label: "Delta (sh eq)", field: (r) => asVal(r.delta_shares), format: (s) => s, colour: "sign" },
    { key: "usd", label: "Delta USD", field: (r) => asVal(r.delta_usd), format: (s) => money(s), colour: "sign", sortable: true },
    { key: "th", label: "Theta $/day", field: (r) => asVal(r.theta_usd_day), format: (s) => money(s), colour: "sign" },
    { key: "vg", label: "Vega $/1%", field: (r) => asVal(r.vega_usd_per_vol_pt), format: (s) => money(s), colour: "sign" },
  ];
  return (
    <Panel title="Net Greeks (model) ▾" state={state}>
      {data && (data.rows.length === 0 ? <Empty text="No equity or option lots with model Greeks" /> : <DataTable caption="Net Greeks by underlying" columns={columns} rows={data.rows} emptyMessage="None" />)}
      {data && data.models.length > 0 && <Empty text={`Model: ${data.models.join(", ")}`} />}
      {data && data.excluded.length > 0 && <Empty text={`Excluded, no model Greeks: ${data.excluded.join(", ")}`} />}
    </Panel>
  );
}

