// ALRT: Alerts (docs/spec/frontend/pages/ALRT.md). Routes from app/api/routers/alerts.py:
// GET /api/alerts/events?ack=false, POST /api/alerts/events/{id}/ack, GET /api/alerts/rules,
// POST /api/alerts/rules, DELETE /api/alerts/rules/{id}. The page does no calculation; it shows
// what the API returns, and a failed route shows as unavailable with its reason.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { apiFetch, getJson, ApiError } from "../../api/client";
import type { Val } from "../../api/val";
import { DataTable, FormField, Panel, type Column, type PanelState } from "../../design";
import { cssVar } from "../../theme/tokens";
import { asVal, queryState } from "../shared/data";

export interface EventRow {
  id: number;
  fired_at: string | null;
  kind: string;
  display_name: string | null;
  message: string | null;
  delivered: string;
  acked_at: string | null;
}

export interface RuleRow {
  id: number;
  instrument: string;
  condition: string | null;
  condition_label: string;
  threshold: string | null;
  status: string;
  created_at: string | null;
}

interface EventsBody {
  rows: EventRow[];
  outbound_enabled: boolean;
}

const EVENT_FIRST = 11;
const RULE_FIRST = 61;
const REFRESH_MS = 30_000;

/** MM/DD HH:MM from an ISO timestamp. Display only; no arithmetic. */
export function shortTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

const text = (v: string | null | undefined): Val<string> => (v ? asVal(v) : { status: "unavailable", reason: "not in API" });

export const eventColumns: Column<EventRow>[] = [
  { key: "time", label: "Time", field: (r) => text(r.fired_at), format: (s) => shortTime(s), align: "left", sortable: true, sortAs: "text" },
  { key: "kind", label: "Kind", field: (r) => asVal(r.kind), format: (s) => s, align: "left" },
  { key: "sec", label: "Security", field: (r) => text(r.display_name), format: (s) => s, align: "left", command: (r) => (r.display_name ? `${r.display_name} ` : "") },
  { key: "msg", label: "Message", field: (r) => text(r.message), format: (s) => s, align: "left" },
  { key: "delivered", label: "Delivered", field: (r) => asVal(r.delivered), format: (s) => s, align: "left" },
  { key: "ack", label: "Ack", field: (r) => (r.acked_at ? asVal(shortTime(r.acked_at)) : { status: "unavailable", reason: "not acknowledged" }), format: (s) => s, align: "left" },
];

export const ruleColumns: Column<RuleRow>[] = [
  { key: "sec", label: "Security", field: (r) => asVal(r.instrument), format: (s) => s, align: "left" },
  { key: "cond", label: "Condition", field: (r) => asVal(r.condition_label), format: (s) => s, align: "left" },
  { key: "thr", label: "Threshold", field: (r) => text(r.threshold), format: (s) => s, align: "right" },
  { key: "status", label: "Status", field: (r) => asVal(r.status), format: (s) => s, align: "left" },
  { key: "created", label: "Created", field: (r) => text(r.created_at), format: (s) => shortTime(s), align: "left" },
];

export function EventsPanel({ state, rows, onAck, busy }: { state: PanelState; rows: EventRow[]; onAck: (r: EventRow) => void; busy: boolean }) {
  return (
    <Panel title="Events ▾" state={state} flex="3 1 640px">
      <DataTable columns={eventColumns} rows={rows} caption="Alert events" rowNumberStart={EVENT_FIRST} emptyMessage="No alert events" />
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "0 8px" }}>
        {rows
          .filter((r) => !r.acked_at)
          .map((r, i) => (
            <button key={r.id} type="button" disabled={busy} onClick={() => onAck(r)} aria-label={`Acknowledge ${EVENT_FIRST + i}`}>
              {`ACK ${EVENT_FIRST + i}`}
            </button>
          ))}
      </div>
    </Panel>
  );
}

export function RulesPanel({ state, rows, onDelete, busy }: { state: PanelState; rows: RuleRow[]; onDelete: (r: RuleRow) => void; busy: boolean }) {
  return (
    <Panel title="Rules ▾" state={state} flex="2 1 380px">
      <DataTable columns={ruleColumns} rows={rows} caption="Alert rules" rowNumberStart={RULE_FIRST} emptyMessage="No rules · fill New Rule below" />
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "0 8px" }}>
        {rows.map((r, i) => (
          <button key={r.id} type="button" disabled={busy} onClick={() => onDelete(r)} aria-label={`Delete rule ${RULE_FIRST + i}`}>
            {`DEL ${RULE_FIRST + i}`}
          </button>
        ))}
      </div>
    </Panel>
  );
}

export function NewRulePanel(p: {
  instrument: string;
  condition: string;
  threshold: string;
  busy: boolean;
  message: string;
  onInstrument: (v: string) => void;
  onCondition: (v: string) => void;
  onThreshold: (v: string) => void;
  onSubmit: () => void;
}) {
  return (
    <Panel title="New Rule ▾" flex="2 1 380px">
      <form
        aria-label="New rule"
        style={{ display: "flex", gap: "8px", alignItems: "center", flexWrap: "wrap", padding: "0 8px" }}
        onSubmit={(e) => {
          e.preventDefault();
          p.onSubmit();
        }}
      >
        <FormField n={1} label="Security" name="instrument" type="text" value={p.instrument} onChange={p.onInstrument} />
        <label>
          2) Condition{" "}
          <select aria-label="Condition" value={p.condition} onChange={(e) => p.onCondition(e.target.value)} style={{ background: cssVar("bg.input"), color: cssVar("text.value") }}>
            <option value="above">price above</option>
            <option value="below">price below</option>
            <option value="change_pct_above">% change above</option>
          </select>
        </label>
        <FormField n={3} label="Threshold" name="threshold" type="text" value={p.threshold} onChange={p.onThreshold} />
        <button type="submit" disabled={p.busy} aria-disabled={p.busy || undefined}>
          {p.busy ? "Adding…" : "4) Add"}
        </button>
        <span role="status" style={{ color: cssVar("text.message") }}>
          {p.message}
        </span>
      </form>
    </Panel>
  );
}

export function AlrtPage() {
  const queryClient = useQueryClient();
  const [instrument, setInstrument] = useState("");
  const [condition, setCondition] = useState("above");
  const [threshold, setThreshold] = useState("");
  const [message, setMessage] = useState("");

  const events = useQuery({
    queryKey: ["alerts", "events"],
    queryFn: () => getJson<EventsBody>("/api/alerts/events"),
    staleTime: REFRESH_MS,
    refetchInterval: REFRESH_MS,
  });
  const rules = useQuery({
    queryKey: ["alerts", "rules"],
    queryFn: () => getJson<{ rows: RuleRow[] }>("/api/alerts/rules"),
    staleTime: REFRESH_MS,
    refetchInterval: REFRESH_MS,
  });

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["alerts"] });
  const failMsg = (err: unknown) => (err instanceof ApiError ? err.message : "API unreachable");

  const ack = useMutation({
    mutationFn: async (row: EventRow) => {
      const res = await apiFetch(`/api/alerts/events/${row.id}/ack`, { method: "POST" });
      if (!res.ok) throw new ApiError(res.status, null, `HTTP ${res.status}`);
    },
    onError: (err) => setMessage(`Ack failed: ${failMsg(err)}`),
    onSettled: refresh,
  });

  const create = useMutation({
    mutationFn: async () => {
      const res = await apiFetch("/api/alerts/rules", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ instrument, condition, threshold }),
      });
      if (!res.ok) throw new ApiError(res.status, null, `HTTP ${res.status}`);
    },
    onSuccess: () => {
      setMessage(`Added rule for ${instrument}`);
      setThreshold("");
    },
    onError: (err) => setMessage(`Add failed: ${failMsg(err)}`),
    onSettled: refresh,
  });

  const del = useMutation({
    mutationFn: async (row: RuleRow) => {
      const res = await apiFetch(`/api/alerts/rules/${row.id}`, { method: "DELETE" });
      if (!res.ok) throw new ApiError(res.status, null, `HTTP ${res.status}`);
    },
    onError: (err) => setMessage(`Delete failed: ${failMsg(err)}`),
    onSettled: refresh,
  });

  const outboundOn = events.data?.outbound_enabled === true;
  const subtitle = `RULES · EVENTS · OUTBOUND ${outboundOn ? "ON" : "PAUSED"}`;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
      <div role="note" style={{ color: cssVar("text.message") }}>
        {subtitle}
      </div>
      {!outboundOn && events.data && <div role="status">Notifications paused (development)</div>}
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "flex-start" }}>
        <EventsPanel
          state={events.isPending && !events.data ? { kind: "loading" } : queryState(events)}
          rows={events.data?.rows ?? []}
          onAck={(r) => ack.mutate(r)}
          busy={ack.isPending}
        />
        <div style={{ display: "flex", flexDirection: "column", gap: "8px", flex: "2 1 380px" }}>
          <RulesPanel
            state={rules.isPending && !rules.data ? { kind: "loading" } : queryState(rules)}
            rows={rules.data?.rows ?? []}
            onDelete={(r) => del.mutate(r)}
            busy={del.isPending}
          />
          <NewRulePanel
            instrument={instrument}
            condition={condition}
            threshold={threshold}
            busy={create.isPending}
            message={message}
            onInstrument={setInstrument}
            onCondition={setCondition}
            onThreshold={setThreshold}
            onSubmit={() => create.mutate()}
          />
        </div>
      </div>
    </div>
  );
}

export default AlrtPage;
