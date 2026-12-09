// PORT tabs 3-4 (#226, FQ9(b)): History (NAV), Checks. Tab 2 (Statistics) is PortStats.tsx.
// The routes are Proposed in PORT.md and owned by #112. A 404 shows "API route not available yet".
import { useQuery } from "@tanstack/react-query";

import type { ChecksResponse, HistoryResponse } from "../../api/schema.gen";
import { getJson } from "../../api/client";
import { fromWire } from "../../api/val";
import { DataTable, Panel, type Column, type PanelState } from "../../design";
import { money } from "../../format";
import { cssVar } from "../../theme/tokens";
import { asVal, queryState } from "../shared/data";

const REFRESH_MS = 60_000;

function Empty({ text }: { text: string }) {
  return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>{text}</p>;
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
    { key: "status", label: "Status", field: (r) => asVal(r.status), format: (s) => s.toUpperCase(), colour: "flag", flagColours: { pass: "text.up", warn: "text.warning", fail: "text.down" } },
    { key: "message", label: "Detail", field: (r) => asVal(r.message), format: (s) => s, align: "left" },
  ];
  return (
    <Panel title="Checks ▾" state={state}>
      {data && (data.rows.length === 0 ? <Empty text="No checks have run yet" /> : <DataTable caption="Portfolio checks" columns={columns} rows={data.rows} emptyMessage="No checks" />)}
    </Panel>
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

