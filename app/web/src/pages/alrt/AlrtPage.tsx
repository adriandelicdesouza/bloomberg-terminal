// ALRT: Alerts (docs/spec/frontend/pages/ALRT.md). Routes from app/api/routers/alerts.py:
// GET /api/alerts/events?ack=false, POST /api/alerts/events/{id}/ack, GET /api/alerts/rules,
// POST /api/alerts/rules, DELETE /api/alerts/rules/{id}. The page does no calculation; it shows
// what the API returns, and a failed route shows as unavailable with its reason.
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";

import { apiFetch, getJson, ApiError } from "../../api/client";
import type { Val } from "../../api/val";
import type { PageProps } from "../../codes/registry";
import { DataTable, FormField, Panel, useDispatch, type Column, type MenuItem, type PanelState } from "../../design";
import { useFieldNumbers } from "../../shell/context";
import { LOCAL_KEY_EVENT } from "../../shell/events";
import { cssVar } from "../../theme/tokens";
import { asVal, queryState } from "../shared/data";
import { rowIndex } from "../shared/rownum";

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
const EVENT_LAST = 59;
const RULE_FIRST = 61;
const RULE_LAST = 89;
/** The row ranges the spec numbers: Events 11-59, Rules 61-89. */
export const EVENT_ROWS = EVENT_LAST - EVENT_FIRST + 1;
export const RULE_ROWS = RULE_LAST - RULE_FIRST + 1;
const STALE_MS = 30_000;
const REFRESH_MS = 60_000;

/** MM/DD HH:MM from an ISO timestamp. Display only; no arithmetic. */
export function shortTime(iso: string | null): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  const p = (n: number) => String(n).padStart(2, "0");
  return `${p(d.getMonth() + 1)}/${p(d.getDate())} ${p(d.getHours())}:${p(d.getMinutes())}`;
}

const DECIMAL = /^[+-]?(\d+(\.\d*)?|\.\d+)$/;

/** Client-side check of the New Rule form; null when it may be submitted. No arithmetic. */
export function newRuleProblem(instrument: string, threshold: string): string | null {
  const missing = [!instrument.trim() && "Security", !threshold.trim() && "Threshold"].filter(Boolean);
  if (missing.length > 0) return `Enter ${missing.join(" and ")} first`;
  if (!DECIMAL.test(threshold.trim())) return "Threshold must be a number";
  return null;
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

const EVENT_MENU: MenuItem[] = [
  { label: "Show: unacknowledged", command: "SHOW UNACK" },
  { label: "Show: all", command: "SHOW ALL" },
  { label: "Acknowledge all", command: "ACK ALL" },
];

/** A button that dispatches its command string: the same string typing it runs. */
function CmdButton({ command, disabled, label }: { command: string; disabled?: boolean; label: string }) {
  const dispatch = useDispatch();
  return (
    <button type="button" data-cmd={command} disabled={disabled} onClick={() => dispatch(command)}>
      {label}
    </button>
  );
}

export function EventsPanel({ state, rows, busy }: { state: PanelState; rows: EventRow[]; busy: boolean }) {
  // The numbers come from the same list the table shows, so "ACK NN" always names the row labelled NN.
  const shown = rows.slice(0, EVENT_ROWS);
  return (
    <Panel title="Events ▾" state={state} flex="3 1 640px" menu={EVENT_MENU}>
      <DataTable columns={eventColumns} rows={shown} caption="Alert events" rowNumberStart={EVENT_FIRST} emptyMessage="No alert events" />
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "0 8px" }}>
        {shown.map((r, i) =>
          r.acked_at ? null : <CmdButton key={r.id} command={`ACK ${EVENT_FIRST + i}`} disabled={busy} label={`ACK ${EVENT_FIRST + i}`} />,
        )}
      </div>
    </Panel>
  );
}

export function RulesPanel({ state, rows, pending, busy }: { state: PanelState; rows: RuleRow[]; pending: number | null; busy: boolean }) {
  const shown = rows.slice(0, RULE_ROWS);
  return (
    <Panel title="Rules ▾" state={state} flex="2 1 380px">
      <DataTable columns={ruleColumns} rows={shown} caption="Alert rules" rowNumberStart={RULE_FIRST} emptyMessage="No rules · fill New Rule below" />
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "0 8px" }}>
        {shown.map((_, i) => (
          <CmdButton key={RULE_FIRST + i} command={`DEL ${RULE_FIRST + i}`} disabled={busy} label={`DEL ${RULE_FIRST + i}`} />
        ))}
        {pending !== null && <CmdButton command="Y" disabled={busy} label={`Y confirm delete ${pending}`} />}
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
          <select
            aria-label="Condition"
            data-field={2}
            value={p.condition}
            onChange={(e) => p.onCondition(e.target.value)}
            style={{ background: cssVar("bg.input"), color: cssVar("text.value") }}
          >
            <option value="above">price above</option>
            <option value="below">price below</option>
            <option value="change_pct_above">% change above</option>
          </select>
        </label>
        <FormField n={3} label="Threshold" name="threshold" type="text" value={p.threshold} onChange={p.onThreshold} />
        <button type="submit" data-field={4} data-submit="" disabled={p.busy} aria-disabled={p.busy || undefined}>
          {p.busy ? "Adding…" : "4) Add"}
        </button>
        <span role="status" style={{ color: cssVar("text.message") }}>
          {p.message}
        </span>
      </form>
    </Panel>
  );
}

export function AlrtPage({ route }: PageProps) {
  const queryClient = useQueryClient();
  // Typed 1-4 focus the New Rule fields (4 submits the form).
  useFieldNumbers([1, 2, 3, 4]);
  const unackOnly = route.kind === "global" && new URLSearchParams(route.query).get("show") === "UNACK";
  // `<TICKER> ALRT` arrives as the route arg and prefills the New Rule security.
  const [instrument, setInstrument] = useState(route.kind === "global" && route.arg ? route.arg.toUpperCase() : "");
  const [condition, setCondition] = useState("above");
  const [threshold, setThreshold] = useState("");
  const [message, setMessage] = useState("");
  const [pending, setPending] = useState<RuleRow | null>(null);

  const events = useQuery({
    queryKey: ["alerts", "events", unackOnly],
    queryFn: () => getJson<EventsBody>(`/api/alerts/events${unackOnly ? "?ack=false" : ""}`),
    staleTime: STALE_MS,
    refetchInterval: REFRESH_MS,
  });
  const rules = useQuery({
    queryKey: ["alerts", "rules"],
    queryFn: () => getJson<{ rows: RuleRow[] }>("/api/alerts/rules"),
    staleTime: STALE_MS,
    refetchInterval: REFRESH_MS,
  });

  const eventRows = (events.data?.rows ?? []).slice(0, EVENT_ROWS);
  const ruleRows = (rules.data?.rows ?? []).slice(0, RULE_ROWS);

  const refresh = () => void queryClient.invalidateQueries({ queryKey: ["alerts"] });
  const failMsg = (err: unknown) => (err instanceof ApiError ? err.message : "API unreachable");

  const ack = useMutation({
    mutationFn: async (rows: EventRow[]) => {
      await Promise.all(
        rows.map(async (row) => {
          const res = await apiFetch(`/api/alerts/events/${row.id}/ack`, { method: "POST" });
          if (!res.ok) throw new ApiError(res.status, null, `HTTP ${res.status}`);
        }),
      );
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
    onSuccess: () => setMessage("Rule deleted"),
    onError: (err) => setMessage(`Delete failed: ${failMsg(err)}`),
    onSettled: () => {
      setPending(null);
      refresh();
    },
  });

  // Typed commands and the buttons both arrive here as local keys (codes.ts: ACK, DEL, Y, SHOW).
  const onLocal = (key: string) => {
    if (key === "Y") {
      if (pending === null) setMessage("Nothing to confirm: type DEL NN first");
      else del.mutate(pending);
      return;
    }
    const [kind, arg = ""] = key.split(":");
    if (kind === "ack") {
      if (arg === "all") {
        const open = eventRows.filter((r) => !r.acked_at);
        if (open.length === 0) setMessage("No unacknowledged events");
        else ack.mutate(open);
        return;
      }
      const n = arg;
      const row = eventRows[rowIndex(arg, EVENT_FIRST, EVENT_ROWS)];
      if (!row) setMessage(`No event row ${n}`);
      else if (row.acked_at) setMessage(`Event ${n} is already acknowledged`);
      else ack.mutate([row]);
      return;
    }
    if (kind === "del") {
      const n = arg;
      const rule = ruleRows[rowIndex(arg, RULE_FIRST, RULE_ROWS)];
      if (!rule) {
        setMessage(`No rule row ${n}`);
        return;
      }
      setPending(rule);
      setMessage(`Type Y to delete rule ${n} (${rule.instrument} ${rule.condition_label} ${rule.threshold ?? ""}), or press its Y button`);
    }
  };
  // Re-subscribed each render so the handler always sees the current rows and pending rule.
  useEffect(() => {
    const h = (e: Event) => onLocal(String((e as CustomEvent<string>).detail));
    window.addEventListener(LOCAL_KEY_EVENT, h);
    return () => window.removeEventListener(LOCAL_KEY_EVENT, h);
  });

  const pendingRow = pending === null ? -1 : ruleRows.findIndex((r) => r.id === pending.id);
  const outboundOn = events.data?.outbound_enabled === true;
  const subtitle = `RULES · EVENTS · OUTBOUND ${outboundOn ? "ON" : "PAUSED"}`;

  return (
    <div style={{ display: "flex", flexDirection: "column", gap: "8px" }}>
      <div role="note" style={{ color: cssVar("text.message") }}>
        {subtitle}
      </div>
      {!outboundOn && events.data && <div role="status">Notifications paused (development)</div>}
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", alignItems: "flex-start" }}>
        <EventsPanel state={events.isPending && !events.data ? { kind: "loading" } : queryState(events)} rows={eventRows} busy={ack.isPending} />
        <div style={{ display: "flex", flexDirection: "column", gap: "8px", flex: "2 1 380px" }}>
          <RulesPanel
            state={rules.isPending && !rules.data ? { kind: "loading" } : queryState(rules)}
            rows={ruleRows}
            pending={pendingRow >= 0 ? RULE_FIRST + pendingRow : null}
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
            onSubmit={() => {
              const problem = newRuleProblem(instrument, threshold);
              if (problem) setMessage(problem);
              else create.mutate();
            }}
          />
        </div>
      </div>
    </div>
  );
}

export default AlrtPage;
