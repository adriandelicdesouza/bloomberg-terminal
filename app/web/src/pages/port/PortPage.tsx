// PORT: Portfolio Overview (docs/spec/frontend/pages/PORT.md). Tab 1 Holdings; tabs 2-4 (#226) are in PortExtras.tsx.
// Tabs are the `tab` query value: PORT 2 opens Stats (the shell writes it; see codes/resolve.ts).
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";

import { registry } from "../../codes/registry";
import { resolve } from "../../codes/resolve";
import type { Command } from "../../codes/route";
import { ApiError, apiFetch, getJson, READ_ONLY_MESSAGE } from "../../api/client";
import { useExport, useQueryParam, useRowNumbers } from "../../shell/context";
import { downloadCsv, exportFilename, toCsv, valCsv } from "../../shell/export";
import { queryState } from "../shared/data";
import { ALLOC_BY, AllocationPanel, type AllocBy, GROUP_BY, type GroupBy, HOLDINGS_FIRST, HoldingsPanel, type HoldingsResponse, type AllocationResponse, WARN_FIRST, WarningsPanel, type WarningsResponse } from "./PortViews";
import { FormField, Panel, type MenuItem } from "../../design";
import { cssVar } from "../../theme/tokens";
import { ChecksTab, HistoryTab, NetGreeksPanel } from "./PortExtras";
import { StatsTab } from "./PortStats";

const REFRESH_MS = 60_000;
/** Holdings rows 11-39 are numbered; 40 and above are not typeable. */
const HOLDINGS_ROWS = 29;

function FundingPanel() {
  const queryClient = useQueryClient();
  const [kind, setKind] = useState<"deposit" | "withdrawal">("deposit");
  const [currency, setCurrency] = useState("USD");
  const [amount, setAmount] = useState("");
  const [date, setDate] = useState(() => new Date().toISOString().slice(0, 10));
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  const submit = async () => {
    if (busy || !amount.trim()) {
      if (!amount.trim()) setMsg("Amount is required");
      return;
    }
    setBusy(true);
    setMsg("");
    try {
      const res = await apiFetch("/api/pf/cash", {
        method: "POST",
        body: JSON.stringify({
          account: "MAIN",
          kind,
          currency: currency.trim().toUpperCase() || "USD",
          amount: amount.trim(),
          entry_date: date,
        }),
      });
      const body = (await res.json()) as { item: { id: number; kind: string; currency: string; amount: string } };
      setMsg(`${body.item.kind} ${body.item.currency} ${body.item.amount} booked (#${body.item.id})`);
      setAmount("");
      void Promise.all(["pf", "portfolio-summary"].map((k) => queryClient.invalidateQueries({ queryKey: [k] })));
    } catch (e) {
      setMsg(e instanceof ApiError ? e.message : "Funding entry failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <Panel title="Funding (Deposit / Withdrawal)">
      <div aria-label="Funding" style={{ display: "flex", flexDirection: "column", gap: "6px", padding: "4px 8px" }}>
        <div style={{ display: "flex", gap: "6px", flexWrap: "wrap", alignItems: "flex-end" }}>
          <FormField
            n={0}
            label="Type"
            name="funding_kind"
            type="select"
            value={kind}
            onChange={(v) => setKind(v as "deposit" | "withdrawal")}
            options={[
              { value: "deposit", label: "Deposit" },
              { value: "withdrawal", label: "Withdrawal" },
            ]}
          />
          <FormField n={0} label="Ccy" name="funding_ccy" type="text" value={currency} onChange={setCurrency} />
          <FormField n={0} label="Amount" name="funding_amt" type="decimal" value={amount} onChange={setAmount} />
          <FormField n={0} label="Date" name="funding_date" type="date" value={date} onChange={setDate} />
          <button type="button" disabled={busy} onClick={() => void submit()}>
            {busy ? "Saving…" : "Submit"}
          </button>
        </div>
        {msg && (
          <p role="status" style={{ margin: 0, color: cssVar(msg.includes("booked") ? "text.value" : "text.message") }}>
            {msg}
          </p>
        )}
      </div>
    </Panel>
  );
}

/** The Holdings tab: holdings, allocation and warnings, with the row numbers 11-39 and 51-59. */
export function HoldingsTab() {
  const [byRaw, setBy] = useQueryParam("by", "group");
  const by: AllocBy = (ALLOC_BY as readonly string[]).includes(byRaw) ? (byRaw as AllocBy) : "group";
  const [groupRaw, setGroup] = useQueryParam("group", "none");
  const group: GroupBy = (GROUP_BY as readonly string[]).includes(groupRaw) ? (groupRaw as GroupBy) : "none";
  const [closedRaw, setClosed] = useQueryParam("closed", "0");
  const closed = closedRaw === "1";
  const holdingsMenu: MenuItem[] = [
    { label: "Group by class", onSelect: () => setGroup("class") },
    { label: "Group by currency", onSelect: () => setGroup("currency") },
    { label: "Group by none", onSelect: () => setGroup("none") },
    { label: `Show closed positions: ${closed ? "on" : "off"}`, onSelect: () => setClosed(closed ? "0" : "1") },
  ];
  const allocMenu: MenuItem[] = ALLOC_BY.map((b) => ({ label: `By ${b}`, onSelect: () => setBy(b) }));
  const holdings = useQuery({ queryKey: ["pf", "holdings"], queryFn: () => getJson<HoldingsResponse>("/api/pf/holdings"), refetchInterval: REFRESH_MS });
  const alloc = useQuery({ queryKey: ["pf", "allocation", by], queryFn: () => getJson<AllocationResponse>(`/api/pf/allocation?by=${by}`), refetchInterval: REFRESH_MS });
  const queryClient = useQueryClient();
  const setTarget = useMutation({
    mutationFn: async (v: { bucket: string; pct: string | null }) => {
      const res = await apiFetch(`/api/pf/allocation/target?by=${by}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ bucket: v.bucket, target_pct: v.pct }),
      });
      if (!res.ok) throw new ApiError(res.status, null, res.status === 401 || res.status === 403 ? READ_ONLY_MESSAGE : `HTTP ${res.status}`);
    },
    onSettled: () => void queryClient.invalidateQueries({ queryKey: ["pf", "allocation"] }),
  });
  const warnings = useQuery({ queryKey: ["pf", "warnings"], queryFn: () => getJson<WarningsResponse>("/api/pf/warnings"), refetchInterval: REFRESH_MS });

  // NN typed on this page runs the row's own command (its API link), resolved with the same grammar.
  const rowMap = useMemo(() => {
    const m: Record<number, Command> = {};
    (holdings.data?.rows ?? []).slice(0, HOLDINGS_ROWS).forEach((r, i) => {
      const c = r.link ? resolve(r.link, { route: null }, registry) : null;
      if (c) m[HOLDINGS_FIRST + i] = c;
    });
    (warnings.data?.rows ?? []).slice(0, 9).forEach((w, i) => {
      const c = w.link ? resolve(w.link, { route: null }, registry) : null;
      if (c) m[WARN_FIRST + i] = c;
    });
    return m;
  }, [holdings.data, warnings.data]);
  useRowNumbers(rowMap);
  // 95) Export writes the holdings as CSV. Values are the API's strings, n/a where the API had none (#602).
  useExport(() => {
    const rowsData = holdings.data?.rows ?? [];
    const header = ["Symbol", "Asset class", "Currency", "Qty", "Last", "MV (USD)", "Day P&L %", "Total P&L %", "FV gap %"];
    const body = rowsData.map((h) => [
      h.display_name,
      h.asset_class,
      h.currency,
      h.qty,
      valCsv(h.last),
      valCsv(h.mv_usd),
      valCsv(h.day_pnl_pct),
      valCsv(h.total_pnl_pct),
      valCsv(h.fv_gap_pct),
    ]);
    const name = exportFilename("PORT", holdings.data?.as_of ?? "");
    downloadCsv(name, toCsv({ header, rows: body }));
    return `Exported ${body.length} rows to ${name}`;
  });

  return (
    <>
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "8px" }}>
        <div style={{ flex: "999 1 700px", display: "flex", flexDirection: "column", gap: "8px" }}>
          <HoldingsPanel state={queryState(holdings)} data={holdings.data} menu={holdingsMenu} group={group} closed={closed} />
        </div>
        <div style={{ flex: "1 1 300px", display: "flex", flexDirection: "column", gap: "8px" }}>
          <AllocationPanel state={queryState(alloc)} data={alloc.data} by={by} menu={allocMenu} onSetTarget={(bucket, pct) => setTarget.mutate({ bucket, pct })} />
          {setTarget.isError && <p role="alert" style={{ margin: "2px 8px" }}>Target not saved: {setTarget.error instanceof Error ? setTarget.error.message : "API unreachable"}</p>}
          <NetGreeksPanel state={queryState(holdings)} data={holdings.data?.net_greeks} />
          <WarningsPanel state={queryState(warnings)} data={warnings.data} />
          <FundingPanel />
        </div>
      </div>
    </>
  );
}

export function PortPage() {
  const [tab] = useQueryParam("tab", "1");
  if (tab === "2") return <StatsTab />;
  if (tab === "3") return <HistoryTab />;
  if (tab === "4") return <ChecksTab />;
  return <HoldingsTab />;
}

export default PortPage;
