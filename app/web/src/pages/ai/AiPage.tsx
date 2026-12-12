// AI: AI Drafts (docs/spec/frontend/pages/AI.md). Routes from app/api/routers/ai.py:
// GET /api/ai/drafts, GET /api/ai/drafts/{id}, POST .../approve, POST .../reject.
// The page does no calculation. A narrative stays labelled "Draft" until it is approved, and figures the
// post-check could not match are underlined. Approve and reject need Y and the write token.
import { useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";

import { ApiError, apiFetch } from "../../api/client";
import type { Command } from "../../codes/route";
import { EmptyState, KeyHints, NumberedRow, Panel, type MenuItem, type PanelState } from "../../design";
import { useRowNumbers } from "../../shell/context";
import { LOCAL_KEY_EVENT } from "../../shell/events";
import { cssVar } from "../../theme/tokens";
import { loadedState, useLoaded } from "../shared/apiData";

export interface DraftRow {
  id: number;
  created_at: string;
  kind: string;
  subject: string;
  status: string;
  post_check: string;
  model: string;
}
export interface DraftsBody {
  rows: DraftRow[];
  runner_enabled: boolean;
}
export interface DiffRow {
  field: string;
  current: string | null;
  proposed: string | null;
}
export interface ToolRef {
  tool: string;
  args?: unknown;
  at?: string | null;
}
export interface DraftDetail {
  id: number;
  kind: string;
  subject: string;
  body?: string | null;
  diff?: DiffRow[] | null;
  rationale?: string | null;
  tool_refs: ToolRef[];
  post_check: string;
  unmatched: string[];
  model: string;
  created_at: string;
  status: string;
  decided_at?: string | null;
}

const STALE = 30 * 1000;
export const FIRST_ROW = 11;
export const ROW_COUNT = 49; // rows 11-59
export const UNMATCHED_TIP = "No matching tool result";
export const BANNER = "AI runner disabled (AI_RUNNER_ENABLED=0)";

const KIND_LABEL: Record<string, string> = {
  narrative: "narrative",
  trade_proposal: "trade",
  order_level_change: "order levels",
  watchlist_change: "watchlist",
};
export const kindLabel = (k: string) => KIND_LABEL[k] ?? k;
const EDIT_KEY: Record<string, string> = { TP: "take_profit", SL: "stop_loss" };

/** "2026-12-06T07:01:00+00:00" -> "12/06 07:01", read from the text (no date maths). */
export function shortStamp(iso: string): string {
  const m = /^\d{4}-(\d{2})-(\d{2})[T ](\d{2}):(\d{2})/.exec(iso);
  return m ? `${m[1]}/${m[2]} ${m[3]}:${m[4]}` : iso;
}

export function statusColour(s: string): string {
  if (s === "applied") return cssVar("text.up");
  if (s === "rejected") return cssVar("text.muted");
  return cssVar("text.value");
}

export function subtitle(runnerEnabled: boolean | null): string {
  return `DRAFTS ONLY · NOTHING CHANGES WITHOUT YOUR APPROVAL · RUNNER ${runnerEnabled ? "ON" : "OFF"}`;
}

/** Split a narrative into plain and unmatched-figure segments. */
export function narrativeSegments(body: string, unmatched: string[]): { text: string; bad: boolean }[] {
  if (unmatched.length === 0) return [{ text: body, bad: false }];
  const esc = unmatched.map((u) => u.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  const parts = body.split(new RegExp(`(${esc.join("|")})`));
  return parts.filter((p) => p !== "").map((p) => ({ text: p, bad: unmatched.includes(p) }));
}

export function DraftsList({
  rows,
  state,
  selectedId,
  onOpen,
  runnerEnabled,
  menu,
}: {
  rows: DraftRow[];
  state: PanelState;
  selectedId: number | null;
  onOpen: (id: number) => void;
  runnerEnabled: boolean;
  menu?: MenuItem[];
}) {
  return (
    <Panel title="Drafts ▾" menu={menu} state={state} flex="2 1 480px">
      {state.kind === "default" &&
        (rows.length === 0 ? (
          <EmptyState message={runnerEnabled ? "No drafts" : "No drafts (runner disabled)"} />
        ) : (
          <table>
            <thead>
              <tr>
                <th scope="col">Created</th>
                <th scope="col">Kind</th>
                <th scope="col">Subject</th>
                <th scope="col">Status</th>
                <th scope="col">Check</th>
                <th scope="col">Model</th>
              </tr>
            </thead>
            <tbody>
              {rows.slice(0, ROW_COUNT).map((r, i) => (
                <NumberedRow key={r.id} n={FIRST_ROW + i} label="">
                  <td>
                    <button
                      type="button"
                      aria-current={r.id === selectedId}
                      onClick={() => onOpen(r.id)}
                      style={{ background: "none", border: 0, color: cssVar("text.label"), font: "inherit", cursor: "pointer" }}
                    >
                      {shortStamp(r.created_at)}
                    </button>
                  </td>
                  <td>{kindLabel(r.kind)}</td>
                  <td>{r.subject}</td>
                  <td style={{ color: statusColour(r.status) }}>{r.status}</td>
                  <td style={{ color: r.post_check === "ok" ? undefined : cssVar("text.warning") }}>{r.post_check}</td>
                  <td style={{ color: cssVar("text.muted") }}>{r.model}</td>
                </NumberedRow>
              ))}
            </tbody>
          </table>
        ))}
    </Panel>
  );
}

export function DraftBody({ draft, showTools }: { draft: DraftDetail; showTools: boolean }) {
  const approved = draft.status === "applied";
  return (
    <div style={{ padding: "2px 8px" }}>
      {draft.kind === "narrative" ? (
        <>
          {!approved && (
            <span role="note" style={{ color: cssVar("text.message"), fontWeight: 700 }}>
              Draft
            </span>
          )}
          <p style={{ margin: "2px 0" }}>
            {narrativeSegments(draft.body ?? "", draft.unmatched).map((s, i) =>
              s.bad ? (
                <u key={i} title={UNMATCHED_TIP} style={{ color: cssVar("text.warning") }}>
                  {s.text}
                </u>
              ) : (
                <span key={i}>{s.text}</span>
              ),
            )}
          </p>
          {draft.unmatched.length > 0 && (
            <p style={{ color: cssVar("text.warning"), margin: "2px 0" }}>Unmatched figures: {draft.unmatched.join(", ")}</p>
          )}
        </>
      ) : (
        <table>
          <thead>
            <tr>
              <th scope="col">Field</th>
              <th scope="col">Current</th>
              <th scope="col">Proposed</th>
            </tr>
          </thead>
          <tbody>
            {(draft.diff ?? []).map((d) => (
              <tr key={d.field}>
                <th scope="row" style={{ textAlign: "left", fontWeight: 400 }}>
                  {d.field}
                </th>
                <td>{d.current ?? "—"}</td>
                <td>{d.proposed ?? "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {draft.rationale && <p style={{ margin: "4px 0" }}>Rationale: {draft.rationale}</p>}
      {showTools && (
        <div>
          <b>Tool calls</b>
          {draft.tool_refs.length === 0 ? (
            <p style={{ margin: 0, color: cssVar("text.muted") }}>None recorded</p>
          ) : (
            <ul style={{ margin: 0, paddingLeft: "16px" }}>
              {draft.tool_refs.map((t, i) => (
                <li key={i}>
                  {t.tool}({JSON.stringify(t.args ?? {})}) · {t.at ?? "no timestamp"}
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
    </div>
  );
}

export type Pending = "approve" | "reject" | null;

export function DraftActions({
  draft,
  pending,
  busy,
  onAsk,
  onConfirm,
  onCancel,
  onEdit,
}: {
  draft: DraftDetail;
  pending: Pending;
  busy: boolean;
  onAsk: (a: "approve" | "reject") => void;
  onConfirm: () => void;
  onCancel: () => void;
  onEdit: () => void;
}) {
  const applied = draft.status === "applied";
  const closed = draft.status !== "draft";
  const appliedTip = applied ? `Applied ${draft.decided_at ? shortStamp(draft.decided_at) : ""}`.trim() : undefined;
  return (
    <div style={{ display: "flex", gap: "10px", padding: "2px 8px", alignItems: "center" }}>
      <button type="button" disabled={closed || busy} title={appliedTip} onClick={() => onAsk("approve")}>
        A approve
      </button>
      <button type="button" disabled={closed || busy} onClick={() => onAsk("reject")}>
        R reject
      </button>
      <button type="button" disabled={closed || busy} title={appliedTip} onClick={onEdit}>
        E edit
      </button>
      {pending && (
        <span role="alert">
          Confirm {pending}? <button type="button" onClick={onConfirm}>Y</button> <button type="button" onClick={onCancel}>Cancel</button>
        </span>
      )}
    </div>
  );
}

function failMsg(err: unknown): string {
  return err instanceof ApiError ? err.message : "Request failed";
}

export function AiPage() {
  const qc = useQueryClient();
  const [status, setStatus] = useState("all");
  const [kind, setKind] = useState("");
  const [selected, setSelected] = useState<number | null>(null);
  const [showTools, setShowTools] = useState(true);
  const [pending, setPending] = useState<Pending>(null);
  const [editing, setEditing] = useState<Record<string, string> | null>(null);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState("");

  const qs = new URLSearchParams({ limit: String(ROW_COUNT) });
  if (status !== "all") qs.set("status", status);
  if (kind) qs.set("kind", kind);
  const list = useLoaded<DraftsBody>(["ai", "drafts", status, kind], `/api/ai/drafts?${qs.toString()}`, STALE);
  const detail = useLoaded<DraftDetail>(["ai", "draft", selected], selected === null ? null : `/api/ai/drafts/${selected}`, STALE);

  const body = list.data?.kind === "ok" ? list.data.data : null;
  const rows = useMemo(() => body?.rows ?? [], [body]);
  const runnerEnabled = body?.runner_enabled ?? false;
  const draft = detail.data?.kind === "ok" ? detail.data.data : null;

  useRowNumbers(useMemo(() => Object.fromEntries(rows.map((_, i): [number, Command] => [FIRST_ROW + i, { kind: "local", key: `open:${FIRST_ROW + i}` }])), [rows]));

  const refresh = () => {
    void qc.invalidateQueries({ queryKey: ["ai"] });
  };

  const run = async (action: "approve" | "reject", edits?: Record<string, string>) => {
    if (!draft) return;
    setBusy(true);
    try {
      const res = await apiFetch(`/api/ai/drafts/${draft.id}/${action}`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: action === "approve" ? JSON.stringify(edits ? { edits } : {}) : undefined,
      });
      if (!res.ok) {
        let why = `HTTP ${res.status}`;
        try {
          const j = (await res.json()) as { detail?: { detail?: string } };
          if (j.detail?.detail) why = j.detail.detail;
        } catch {
          /* keep the HTTP reason */
        }
        setMessage(`${action} failed: ${why}`);
      } else {
        setMessage(action === "approve" ? `Draft ${draft.id} approved` : `Draft ${draft.id} rejected`);
        setEditing(null);
        refresh();
      }
    } catch (err) {
      setMessage(`${action} failed: ${failMsg(err)}`);
    } finally {
      setPending(null);
      setBusy(false);
    }
  };

  const startEdit = () => {
    if (!draft) return;
    const fields = draft.kind === "narrative" || !draft.diff ? [] : draft.diff;
    if (fields.length === 0) {
      setMessage("Nothing to edit on this draft");
      return;
    }
    setEditing(Object.fromEntries(fields.map((d) => [EDIT_KEY[d.field] ?? d.field, d.proposed ?? ""])));
  };

  const onKey = (key: string) => {
    if (key.startsWith("open:")) {
      const target = key.slice(5);
      const r = rows.find((_, i) => String(FIRST_ROW + i) === target);
      if (r) {
        setSelected(r.id);
        setPending(null);
        setEditing(null);
      } else setMessage(`No draft row ${target}`);
      return;
    }
    if (key === "N") {
      if (rows.length === 0) return;
      const i = rows.findIndex((r) => r.id === selected);
      const next = rows[(i + 1) % rows.length];
      if (next) setSelected(next.id);
      setPending(null);
      setEditing(null);
      return;
    }
    if (!draft) {
      setMessage("Open a draft first (11-59)");
      return;
    }
    if (key === "A" || key === "R") {
      if (draft.status !== "draft") setMessage(`Draft ${draft.id} is already ${draft.status}`);
      else setPending(key === "A" ? "approve" : "reject");
    } else if (key === "E") startEdit();
    else if (key === "Y") {
      if (pending) void run(pending);
      else setMessage("Nothing to confirm: press A or R first");
    }
  };
  useEffect(() => {
    const h = (e: Event) => onKey(String((e as CustomEvent<string>).detail));
    window.addEventListener(LOCAL_KEY_EVENT, h);
    return () => window.removeEventListener(LOCAL_KEY_EVENT, h);
  });

  const statusMenu: MenuItem[] = ["draft", "applied", "rejected", "all"].map((s) => ({ label: `Status: ${s}`, onSelect: () => setStatus(s) }));
  const kinds: { value: string; label: string }[] = [
    { value: "narrative", label: "narrative" },
    { value: "trade_proposal", label: "trade" },
    { value: "order_level_change", label: "order levels" },
    { value: "watchlist_change", label: "watchlist" },
    { value: "", label: "all" },
  ];
  const kindMenu: MenuItem[] = kinds.map((k) => ({ label: `Kind: ${k.label}`, onSelect: () => setKind(k.value) }));

  const detailState: PanelState = selected === null ? { kind: "default" } : loadedState(detail);

  return (
    <>
      <p style={{ margin: "4px 8px", color: cssVar("text.label") }}>{subtitle(body ? runnerEnabled : null)}</p>
      {body && !runnerEnabled && (
        <p role="status" style={{ margin: "0 8px", color: cssVar("text.message") }}>
          {BANNER}
        </p>
      )}
      {message && (
        <p role="status" style={{ margin: "0 8px" }}>
          {message}
        </p>
      )}
      <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "0 8px" }}>
        <DraftsList rows={rows} state={loadedState(list)} selectedId={selected} onOpen={setSelected} runnerEnabled={runnerEnabled} menu={[...statusMenu, ...kindMenu]} />
        <Panel
          title={draft ? `Draft ${draft.id} · ${kindLabel(draft.kind)} ▾` : "Draft ▾"}
          menu={[{ label: showTools ? "Hide tool calls" : "Show tool calls", onSelect: () => setShowTools((v) => !v) }]}
          state={detailState}
          flex="3 1 640px"
        >
          {selected === null && <EmptyState message="Open a draft (11-59)" />}
          {draft && (
            <>
              <DraftBody draft={draft} showTools={showTools} />
              {editing && (
                <form
                  style={{ padding: "2px 8px" }}
                  onSubmit={(e) => {
                    e.preventDefault();
                    void run("approve", editing);
                  }}
                >
                  {Object.entries(editing).map(([k, v]) => (
                    <label key={k} style={{ display: "block" }}>
                      {k}{" "}
                      <input value={v} onChange={(e) => setEditing({ ...editing, [k]: e.target.value })} />
                    </label>
                  ))}
                  <button type="submit" disabled={busy}>
                    Approve with edits
                  </button>{" "}
                  <button type="button" onClick={() => setEditing(null)}>
                    Cancel
                  </button>
                </form>
              )}
              <DraftActions draft={draft} pending={pending} busy={busy} onAsk={setPending} onConfirm={() => {
                  if (pending) void run(pending);
                }} onCancel={() => setPending(null)} onEdit={startEdit} />
            </>
          )}
        </Panel>
      </div>
      <KeyHints hints={[{ key: "A", text: "approve", command: "A" }, { key: "R", text: "reject", command: "R" }, { key: "E", text: "edit", command: "E" }, { key: "N", text: "next", command: "N" }]} />
    </>
  );
}
