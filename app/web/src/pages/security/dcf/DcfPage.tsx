// Security code DCF: the classic what-if (FQ9(c), issue #227). Docs: pages/SEC-DCF.md.
// The browser computes nothing: every result and the WACC preview come from the API calculator via
// an open POST. Nothing is stored unless you save a scenario (Scenarios.tsx); unsaved inputs live in this page only.
import { useEffect, useRef, useState, type FormEvent } from "react";

import type { Val } from "../../../api/val";
import { apiFetch, ApiError } from "../../../api/client";
import { FormField, Panel, DataTable, type Column } from "../../../design";
import { millions, money, pct, price } from "../../../format";
import type { PageProps } from "../../../codes/registry";
import { cssVar } from "../../../theme/tokens";
import { CHART_DRIVER_KEYS, ScenarioPanel } from "./Scenarios";
import { StatementsPanel } from "./Statements";
import { ForecastStatementsPanel } from "./ForecastStatements";
import { ONE_HOUR, mapVal, panelState, useSecData, useSecurityId } from "../common";
import type { WhatIfDefaults, WhatIfInput, WhatIfResult } from "../types";

export const DECIMAL = /^-?\d+(\.\d+)?$/;

/** A decimal typed by the user is checked for shape only; it is sent as the string the user typed. */
export function inputError(value: string): string | undefined {
  return DECIMAL.test(value.trim()) ? undefined : "Enter a decimal number, for example 0.085";
}

/** Human unit for an input, shown as text next to the label (values are never scaled here). */
const UNIT_TEXT: Record<WhatIfInput["unit"], string> = { pct: "as decimal fraction (0.085 = 8.5%)", x: "multiple", usd: "USD", m: "USD millions", year: "year" };

/** The form's own inputs: chart-defined drivers are sent as paths, never as a second value. */
export function formInputs(values: Record<string, string>): Record<string, string> {
  const out: Record<string, string> = {};
  for (const [k, v] of Object.entries(values)) if (!(CHART_DRIVER_KEYS as readonly string[]).includes(k)) out[k] = v;
  return out;
}

export function dcfBody(values: Record<string, string>, mode: "full" | "wacc", paths?: Record<string, string[]>): string {
  const inputs: Record<string, string> = {};
  for (const [k, v] of Object.entries(formInputs(values))) inputs[k] = v.trim();
  const body: { mode: string; inputs: Record<string, string>; paths?: Record<string, string[]> } = { mode, inputs };
  if (paths && Object.keys(paths).length > 0) body.paths = paths;
  return JSON.stringify(body);
}

const plain = (s: string) => s;

type YearRow = { year: Val<string>; fcf: Val<string>; pv: Val<string> };

const YEAR_COLUMNS: Column<YearRow>[] = [
  { key: "year", label: "Year", field: (r) => r.year, format: plain, align: "left" },
  { key: "fcf", label: "FCF", field: (r) => r.fcf, format: plain },
  { key: "pv", label: "PV", field: (r) => r.pv, format: plain },
];

export interface DcfViewProps {
  defaults?: Val<WhatIfDefaults>;
  values: Record<string, string>;
  onChange: (key: string, value: string) => void;
  onRun: (mode: "full" | "wacc") => void;
  busy: boolean;
  result?: Val<WhatIfResult>;
  message?: string;
}

export function DcfForm(p: DcfViewProps) {
  const inputs = (p.defaults && (p.defaults.status === "ok" || p.defaults.status === "stale") ? p.defaults.value.inputs : []).filter(
    (i) => !(CHART_DRIVER_KEYS as readonly string[]).includes(i.key),
  );
  const onSubmit = (e: FormEvent) => {
    e.preventDefault();
    p.onRun("full");
  };
  const anyError = inputs.some((i) => inputError(p.values[i.key] ?? "") !== undefined);
  return (
    <div>
        <Panel title="DCF What-if · engine inputs" state={panelState(p.defaults)}>
          <form onSubmit={onSubmit} aria-label="DCF what-if inputs" style={{ display: "grid", gap: "6px", padding: "4px 8px" }}>
            {inputs.map((i, idx) => (
              <FormField
                key={i.key}
                n={idx + 1}
                label={i.label}
                name={i.key}
                type="decimal"
                value={p.values[i.key] ?? i.value}
                onChange={(v) => p.onChange(i.key, v)}
                error={inputError(p.values[i.key] ?? i.value)}
                hint={UNIT_TEXT[i.unit]}
                required
              />
            ))}
            <div style={{ display: "flex", gap: "10px" }}>
              <button type="button" onClick={() => p.onRun("wacc")} disabled={p.busy || anyError} style={{ cursor: "pointer" }}>
                Preview WACC
              </button>
              <button type="submit" disabled={p.busy || anyError} style={{ cursor: "pointer" }}>
                Run what-if
              </button>
            </div>
            {p.message && (
              <p role="status" style={{ margin: 0, color: cssVar("text.message") }}>
                {p.message}
              </p>
            )}
            <p style={{ margin: 0, color: cssVar("text.muted") }}>Nothing is stored unless you save a scenario. Results come from the API calculator for these inputs only.</p>
          </form>
        </Panel>
    </div>
  );
}

export function DcfResults({ result }: { result?: Val<WhatIfResult> }) {
  const r = result && (result.status === "ok" || result.status === "stale") ? result.value : undefined;
  return (
    <div style={{ display: "grid", gap: "8px" }}>
        <Panel title="Result" state={result ? panelState(result) : { kind: "empty", message: "Run the what-if to see a result" }}>
          {r && (
            <dl className="num" style={{ display: "grid", gridTemplateColumns: "max-content 1fr", gap: "2px 12px", margin: "4px 8px" }}>
              <dt>WACC</dt>
              <dd style={{ margin: 0 }}>{shownVal(mapVal(r.wacc, (s) => pct(s, "yield")))}</dd>
              <dt>Fair value / share</dt>
              <dd style={{ margin: 0 }}>{shownVal(mapVal(r.fair_value, price))}</dd>
              <dt>Enterprise value (USD m)</dt>
              <dd style={{ margin: 0 }}>{shownVal(mapVal(r.enterprise_value, (s) => millions(s)))}</dd>
            </dl>
          )}
        </Panel>
        <Panel title="Year by year" state={{ kind: "default" }}>
          <DataTable
            columns={YEAR_COLUMNS}
            rows={r ? r.rows.map((x) => ({ year: { status: "ok" as const, value: x.year, source: "API calculator", as_of: r.as_of }, fcf: mapVal(x.fcf, (s) => money(s)), pv: mapVal(x.pv, (s) => money(s)) })) : []}
            caption="DCF year by year"
            emptyMessage="No result yet"
          />
        </Panel>
    </div>
  );
}

export function DcfView(p: DcfViewProps) {
  return (
    <div style={{ display: "grid", gap: "8px" }}>
      <DcfForm {...p} />
      <DcfResults result={p.result} />
    </div>
  );
}


function shownVal(v: Val<string>): string {
  if (v.status === "ok" || v.status === "stale") return v.value;
  return v.status === "warming_up" ? `warming up: ${v.reason}` : `n/a: ${v.reason}`;
}

export default function DcfPage({ route }: PageProps) {
  const sec = route.kind === "security" ? route.sec : "";
  const id = useSecurityId(sec);
  const defaults = useSecData<WhatIfDefaults>(id, "dcf-defaults", (i) => `/api/val/${i}/whatif/defaults`, ONE_HOUR);
  const [edits, setEdits] = useState<Record<string, string>>({});
  const [result, setResult] = useState<Val<WhatIfResult> | undefined>(undefined);
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<string | undefined>(undefined);
  const [open, setOpen] = useState<{ id: number; name: string } | null>(null);
  const [pathEdits, setPathEdits] = useState<Record<string, string[]>>({});
  const values = { ...defaultsMap(defaults), ...edits };
  // Yearly paths: the engine's defaults until a point is dragged (or a scenario is opened).
  const paths = { ...defaultPaths(defaults), ...pathEdits };
  const setPoint = (key: string, year: number, fraction: string) =>
    setPathEdits((prev) => {
      const current = prev[key] ?? paths[key] ?? [];
      return { ...prev, [key]: current.map((v, i) => (i === year ? fraction : v)) };
    });

  const run = async (mode: "full" | "wacc") => {
    if (id.kind !== "found") return;
    setBusy(true);
    setMessage(undefined);
    try {
      const res = await apiFetch(`/api/val/${id.id}/whatif`, { method: "POST", headers: { "Content-Type": "application/json" }, body: dcfBody(values, mode, paths) });
      if (!res.ok) {
        setResult({ status: "unavailable", reason: `HTTP ${res.status}` });
        setMessage(`Calculator refused the inputs (HTTP ${res.status})`);
      } else {
        const body = (await res.json()) as WhatIfResult;
        setResult({ status: "ok", value: body, source: "API calculator", as_of: body.as_of });
      }
    } catch (e) {
      const reason = e instanceof ApiError ? e.message : "API unreachable";
      setResult({ status: "unavailable", reason });
    } finally {
      setBusy(false);
    }
  };

  // Keep the latest run for the effects below.
  const runRef = useRef(run);
  useEffect(() => {
    runRef.current = run;
  });
  // First load: value the base case once the defaults are in, so the page shows a fair value.
  const defaultsReady = defaults?.status === "ok" || defaults?.status === "stale";
  useEffect(() => {
    if (defaultsReady && id.kind === "found") void runRef.current("full");
  }, [defaultsReady, id.kind]);

  // Drivers changed: rerun the valuation after a short pause, so fair value follows the statements.
  const editedPaths = Object.keys(pathEdits).length > 0;
  useEffect(() => {
    if (!editedPaths || id.kind !== "found") return undefined;
    const timer = setTimeout(() => void runRef.current("full"), 600);
    return () => clearTimeout(timer);
  }, [editedPaths, JSON.stringify(pathEdits), id.kind]); // eslint-disable-line react-hooks/exhaustive-deps

  // Workflow order: assumptions (drivers, with forecast levels to drag), the DCF inputs, saved scenarios, then results.
  const ready = id.kind === "found";
  return (
    <div style={{ display: "grid", gap: "8px", padding: "0 8px 8px" }}>
      {ready && <StatementsPanel instrumentId={id.id} paths={paths} onPathChange={setPoint} />}
      {ready && <ForecastStatementsPanel instrumentId={id.id} paths={paths} />}
      <DcfForm
        defaults={defaults}
        values={formInputs(values)}
        onChange={(k, v) => setEdits((prev) => ({ ...prev, [k]: v }))}
        onRun={run}
        busy={busy}
        result={result}
        message={message}
      />
      {ready && (
        <ScenarioPanel
          instrumentId={id.id}
          values={formInputs(values)}
          paths={paths}
          openId={open?.id ?? null}
          onOpen={setOpen}
          onLoad={(inputs, loaded) => {
            setEdits(inputs);
            setPathEdits(loaded);
          }}
        />
      )}
      <DcfResults result={result} />
    </div>
  );
}

function defaultPaths(d: Val<WhatIfDefaults> | undefined): Record<string, string[]> {
  if (!d || (d.status !== "ok" && d.status !== "stale")) return {};
  return d.value.paths ?? {};
}

function defaultsMap(d: Val<WhatIfDefaults> | undefined): Record<string, string> {
  if (!d || (d.status !== "ok" && d.status !== "stale")) return {};
  return Object.fromEntries(d.value.inputs.map((i) => [i.key, i.value]));
}
