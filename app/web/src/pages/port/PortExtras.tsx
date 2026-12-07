// PORT tabs 2-4 (#226, FQ9(b)): Stats (weights, risk share, group table), History (NAV), Checks.
// The routes are Proposed in PORT.md and owned by #112. A 404 shows "API route not available yet".
import { useQuery } from "@tanstack/react-query";

import type { Val } from "../../api/val";
import { getJson } from "../../api/client";
import { DataTable, Panel, type Column, type PanelState } from "../../design";
import { cssVar } from "../../theme/tokens";
import { money, pct } from "../../format";
import { asVal, queryState } from "../shared/data";
import { type AllocationResponse } from "./PortViews";

export interface StatsResponse {
  rows: { id: string; display_name: string; weight: Val<string>; risk_share: Val<string> }[];
  as_of: string;
}

export interface HistoryResponse {
  rows: { date: string; nav_usd: Val<string>; day_pnl_usd: Val<string> }[];
  as_of: string;
}

export interface ChecksResponse {
  rows: { id: string; check: string; status: "pass" | "warn" | "fail"; message: string }[];
  as_of: string;
}

const REFRESH_MS = 60_000;

function Empty({ text }: { text: string }) {
  return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>{text}</p>;
}

export function StatsPanel({ state, data }: { state: PanelState; data?: StatsResponse }) {
  const columns: Column<StatsResponse["rows"][number]>[] = [
    { key: "name", label: "Security", field: (r) => asVal(r.display_name), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
    { key: "weight", label: "Weight", field: (r) => r.weight, format: (s) => pct(s), sortable: true },
    { key: "risk", label: "Risk share", field: (r) => r.risk_share, format: (s) => pct(s), sortable: true },
  ];
  return (
    <Panel title="Weights and Risk Share ▾" state={state}>
      {data && (data.rows.length === 0 ? <Empty text="No positions · type TRD to book a trade" /> : <DataTable caption="Weights and risk share" columns={columns} rows={data.rows} emptyMessage="No positions" />)}
    </Panel>
  );
}

/** The group pie of the old UI, as a table (FQ9(b): the spec avoids pie charts). */
export function GroupPanel({ state, data }: { state: PanelState; data?: AllocationResponse }) {
  const columns: Column<AllocationResponse["rows"][number]>[] = [
    { key: "group", label: "Group", field: (r) => asVal(r.bucket), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
    { key: "weight", label: "Weight", field: (r) => r.current_pct, format: (s) => pct(s), sortable: true },
  ];
  return (
    <Panel title="Group Weights (table) ▾" state={state}>
      {data && (data.rows.length === 0 ? <Empty text="No groups yet" /> : <DataTable caption="Group weights" columns={columns} rows={data.rows} emptyMessage="No groups yet" />)}
    </Panel>
  );
}

export function HistoryPanel({ state, data }: { state: PanelState; data?: HistoryResponse }) {
  const columns: Column<HistoryResponse["rows"][number]>[] = [
    { key: "date", label: "Date", field: (r) => asVal(r.date), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
    { key: "nav", label: "NAV USD", field: (r) => r.nav_usd, format: (s) => money(s), sortable: true },
    { key: "day", label: "Day P&L USD", field: (r) => r.day_pnl_usd, format: (s) => money(s), colour: "sign" },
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
    { key: "status", label: "Status", field: (r) => asVal(r.status), format: (s) => s.toUpperCase(), colour: "flag", flagColours: { pass: "text.up", warn: "text.warning", fail: "text.down" } },
    { key: "message", label: "Detail", field: (r) => asVal(r.message), format: (s) => s, align: "left" },
  ];
  return (
    <Panel title="Checks ▾" state={state}>
      {data && (data.rows.length === 0 ? <Empty text="No checks have run yet" /> : <DataTable caption="Portfolio checks" columns={columns} rows={data.rows} emptyMessage="No checks" />)}
    </Panel>
  );
}

export function StatsTab() {
  const stats = useQuery({ queryKey: ["pf", "stats"], queryFn: () => getJson<StatsResponse>("/api/pf/stats"), refetchInterval: REFRESH_MS });
  const groups = useQuery({ queryKey: ["pf", "allocation", "group"], queryFn: () => getJson<AllocationResponse>("/api/pf/allocation?by=group"), refetchInterval: REFRESH_MS });
  return (
    <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "8px" }}>
      <div style={{ flex: "999 1 700px" }}>
        <StatsPanel state={queryState(stats)} data={stats.data} />
      </div>
      <div style={{ flex: "1 1 300px" }}>
        <GroupPanel state={queryState(groups)} data={groups.data} />
      </div>
    </div>
  );
}

export function HistoryTab() {
  const history = useQuery({ queryKey: ["pf", "history"], queryFn: () => getJson<HistoryResponse>("/api/pf/history"), refetchInterval: REFRESH_MS });
  return (
    <div style={{ padding: "8px" }}>
      <HistoryPanel state={queryState(history)} data={history.data} />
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

