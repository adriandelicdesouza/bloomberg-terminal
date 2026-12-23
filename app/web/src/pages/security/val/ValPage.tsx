// Security tab 1: VAL (Valuation). docs/spec/frontend/pages/SEC-VAL.md.
// The container fetches; ValView is pure and renders every state from props (tested statically).
import { useState, type ReactNode } from "react";

import type { Val } from "../../../api/val";
import { Density } from "../../../charts";
import { DataTable, KeyHints, Panel, type Column, type MenuItem } from "../../../design";
import { price, pctChg, pts } from "../../../format";
import type { Command } from "../../../codes/route";
import type { PageProps } from "../../../codes/registry";
import { useRowNumbers } from "../../../shell/context";
import { cssVar } from "../../../theme/tokens";
import { occSymbol } from "../../../codes/grammar";
import { ContractDetailPanel } from "../opt/ContractDetail";
import { TEN_MINUTES, formatVal, mapVal, panelState, useSecData, useSecurityId, valText, type SecId } from "../common";
import { InputsPanel, PANEL_INPUTS, type CagrBody, type DistBody, type InputRowData } from "./InputsPanel";
import { DriverPathsPanel, type DefaultsVal, type DriverSeriesVal } from "./DriverPathsPanel";
import { SensitivityView, sensitivityRange, type SensitivityBody } from "./SensitivityPanel";
import { WaccView, type WaccBody } from "./WaccPanel";
import { ForecastStatementsPanel } from "../dcf/ForecastStatements";
import { ValExportButtons } from "./ValExport";
import { CompsPanel } from "./CompsPanel";
import type { Audit, AuditRow, Belief, Draft, Signals, SignalRow, ValLatest, ValRow } from "../types";

const HINTS = [
  { key: "2", text: "options", command: "2" },
  { key: "3", text: "vol surface", command: "3" },
  { key: "GP", text: "price graph", command: "GP" },
  { key: "11-39", text: "open a row", command: "11" },
];

/** A row of the Fair Value table, already formatted from the API's values (the browser formats only). */
interface FvRow {
  label: string;
  prior: Val<string>;
  current: Val<string>;
  change: Val<string>;
  source: string;
  as_of: string;
}

const CHANGE_FORMAT: Record<ValRow["format"], (s: string) => string> = {
  price: pctChg,
  pct: pts,
  pctChg,
  range: (s) => s,
};

export function fairValueRows(rows: ValRow[]): FvRow[] {
  return rows.map((r) => ({
    label: r.label,
    prior: formatVal(r.prior, r.format),
    current: formatVal(r.current, r.format),
    change: mapVal(r.change, CHANGE_FORMAT[r.format]),
    source: r.source,
    as_of: r.as_of,
  }));
}

const plain = (s: string) => s;

const FV_COLUMNS: Column<FvRow>[] = [
  { key: "field", label: "Field", field: (r) => ({ status: "ok", value: r.label, source: r.source, as_of: r.as_of }), format: plain, align: "left", colour: "none" },
  { key: "prior", label: "Prior Run", field: (r) => r.prior, format: plain },
  { key: "curr", label: "Curr", field: (r) => r.current, format: plain },
  { key: "change", label: "Change", field: (r) => r.change, format: plain, colour: "sign" },
];

const AUDIT_STATUS_COLOURS = { PASS: "text.up", LONG: "text.up", FAIL: "text.down", SHORT: "text.down", WARN: "text.warning" } as const;

interface CheckRow {
  label: string;
  value: Val<string>;
  delta: Val<string> | null;
  status: string;
  source: string;
  as_of: string;
}

const CHECK_COLUMNS: Column<CheckRow>[] = [
  { key: "check", label: "Check", field: (r) => ({ status: "ok", value: r.label, source: r.source, as_of: r.as_of }), format: plain, align: "left" },
  { key: "value", label: "Value", field: (r) => r.value, format: plain },
  { key: "delta", label: "Δ vs erp", field: (r) => r.delta ?? { status: "unavailable", reason: "engine row" }, format: plain },
  {
    key: "status",
    label: "Status",
    field: (r) => ({ status: "ok", value: r.status, source: r.source, as_of: r.as_of }),
    format: plain,
    colour: "flag",
    flagColours: AUDIT_STATUS_COLOURS,
  },
];

function auditToCheck(r: AuditRow, asOf: string): CheckRow {
  return { label: r.label, value: r.value, delta: r.delta_vs_engine ? mapVal(r.delta_vs_engine, pctChg) : null, status: r.status, source: "audit", as_of: asOf };
}

function signalToCheck(r: SignalRow, asOf: string): CheckRow {
  return { label: r.label, value: r.value, delta: null, status: r.status, source: "signals", as_of: asOf };
}

export interface ValViewProps {
  /** The security's instrument id, for panels that call the API. */
  instrumentId?: number;
  /** Input CAGR and own-history rows, fetched by the container. */
  inputRows?: InputRowData[];
  drivers?: Val<{ drivers: DriverSeriesVal[]; as_of?: string | null }>;
  defaults?: Val<DefaultsVal & { as_of?: string | null }>;
  latest?: Val<ValLatest>;
  belief?: Val<Belief>;
  audit?: Val<Audit>;
  signals?: Val<Signals>;
  /** WACC x terminal growth grid, computed by the API. */
  sensitivity?: Val<SensitivityBody>;
  /** WACC inputs, from the whatif defaults the page already loads. */
  wacc?: Val<WaccBody>;
  /** A draft, "none" when there is no draft yet, or undefined while loading. */
  draft?: Val<Draft> | "none";
  runnerDisabled?: boolean;
}

/** Belief items toggle parts of this panel; the state stays in the panel (no URL or route). */
function BeliefPanel({ belief }: { belief?: Val<Belief> }) {
  const [showDensity, setShowDensity] = useState(true);
  const [showDraws, setShowDraws] = useState(true);
  const menu: MenuItem[] = [
    { label: "Show density", onSelect: () => setShowDensity((v) => !v) },
    { label: "Show draws count", onSelect: () => setShowDraws((v) => !v) },
  ];
  const b = belief && (belief.status === "ok" || belief.status === "stale") ? belief.value : undefined;
  const lo = b && b.p10.status === "ok" ? b.p10.value : undefined;
  const hi = b && b.p90.status === "ok" ? b.p90.value : undefined;
  const markers = [];
  if (b && b.price.status === "ok") markers.push({ label: `Price ${price(b.price.value)}`, value: b.price.value, colourToken: "chart.s2" as const });
  if (b && b.fair_value.status === "ok") markers.push({ label: `Fair ${price(b.fair_value.value)}`, value: b.fair_value.value, colourToken: "chart.s1" as const });
  const readout = b
    ? `P10 ${valText(b.p10, price)} · P50 ${valText(b.p50, price)} · P90 ${valText(b.p90, price)}${showDraws ? ` · draws ${b.draws}` : ""} · run ${b.run_at}`
    : valText(belief, () => "");
  return (
    <Panel title="Belief Band · 10-90% ▾" menu={menu} state={panelState(belief)}>
      {!showDensity && b ? (
        <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>Density hidden (Show density)</p>
      ) : b && b.density && b.density.length > 0 ? (
        <Density
          ariaLabel="Belief band, 10 to 90 percent"
          points={b.density}
          markers={markers}
          band={lo !== undefined && hi !== undefined ? { lo, hi } : undefined}
          xFormat={price}
          state={{ kind: "default" }}
          height={180}
        />
      ) : (
        <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>{b ? "No density for this run" : valText(belief, () => "")}</p>
      )}
      <p className="num" style={{ margin: "2px 8px", color: cssVar("text.secondary") }}>
        {readout}
      </p>
    </Panel>
  );
}

function Narrative({ draft, runnerDisabled }: { draft?: Val<Draft> | "none"; runnerDisabled: boolean }) {
  const [detail, setDetail] = useState(false);
  const [notice, setNotice] = useState<string | null>(null);
  const menu: MenuItem[] = [
    { label: "Open in AI", onSelect: () => setNotice("Open in AI is part of M6 and is not built yet") },
    { label: "Model and time", onSelect: () => setDetail((v) => !v) },
  ];
  const meta = draft && draft !== "none" && (draft.status === "ok" || draft.status === "stale") ? draft.value : undefined;
  const heading = draft && draft !== "none" && draft.status === "ok" && draft.value.approved_at ? `AI Narrative (Approved ${draft.value.approved_at})` : "AI Narrative (Draft)";
  let body: ReactNode;
  if (runnerDisabled) body = <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>AI runner disabled (AI_RUNNER_ENABLED=0)</p>;
  else if (draft === undefined) body = null;
  else if (draft === "none") body = <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>No narrative yet</p>;
  else if (draft.status === "ok" || draft.status === "stale") {
    body = (
      <div style={{ margin: "4px 8px" }}>
        <p style={{ margin: "0 0 4px" }}>{draft.value.text}</p>
        {draft.value.check_failed && (
          <span style={{ color: cssVar("text.warning"), fontWeight: 700 }}>
            CHECK <span style={{ fontWeight: 400, color: cssVar("text.secondary") }}>· figures in this draft do not match tool results</span>
          </span>
        )}
        <p style={{ color: cssVar("text.muted"), margin: "4px 0 0" }}>
          Model {draft.value.model} · {draft.value.created_at} · drafts explain numbers and never produce them
        </p>
      </div>
    );
  } else body = <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>{draft.reason}</p>;
  return (
    <Panel title={`${heading} ▾`} menu={menu} state={{ kind: "default" }}>
      {body}
      {detail && meta && (
        <p className="num" style={{ color: cssVar("text.muted"), margin: "2px 8px" }}>
          Model {meta.model} · created {meta.created_at}{meta.as_of ? ` · as of ${meta.as_of}` : ""}
        </p>
      )}
      {notice && <p style={{ color: cssVar("text.muted"), margin: "2px 8px" }}>{notice}</p>}
    </Panel>
  );
}

const INPUT_COLUMNS: Column<FvRow>[] = [
  { key: "input", label: "Input", field: (r) => ({ status: "ok", value: r.label, source: r.source, as_of: r.as_of }), format: plain, align: "left" },
  { key: "value", label: "Value", field: (r) => r.current, format: plain },
  { key: "source", label: "Source", field: (r) => ({ status: "ok", value: r.source, source: r.source, as_of: r.as_of }), format: plain, align: "left" },
  { key: "as_of", label: "As of", field: (r) => ({ status: "ok", value: r.as_of, source: r.source, as_of: r.as_of }), format: plain, align: "left" },
];

export function ValView(p: ValViewProps) {
  // Popovers and notices from the ▾ menus. Their content comes from the API values already on the page.
  const [open, setOpen] = useState<string | null>(null);
  const toggle = (key: string) => () => setOpen((cur) => (cur === key ? null : key));
  const [auditNotice, setAuditNotice] = useState<string | null>(null);
  const latest = p.latest;
  const latestBody = latest && (latest.status === "ok" || latest.status === "stale") ? latest.value : undefined;
  const fv = latest && (latest.status === "ok" || latest.status === "stale") ? fairValueRows(latest.value.rows) : [];
  const audit = p.audit && (p.audit.status === "ok" || p.audit.status === "stale") ? p.audit.value : undefined;
  const signals = p.signals && (p.signals.status === "ok" || p.signals.status === "stale") ? p.signals.value : undefined;
  const auditRows = audit ? audit.rows.map((r) => auditToCheck(r, audit.as_of)) : [];
  const sensBody = p.sensitivity && (p.sensitivity.status === "ok" || p.sensitivity.status === "stale") ? p.sensitivity.value : undefined;
  const range = sensBody ? sensitivityRange(sensBody) : null;
  // Stale grids still carry their values, so their source and as-of are shown too (not n/a).
  const sensLive = p.sensitivity && (p.sensitivity.status === "ok" || p.sensitivity.status === "stale") ? p.sensitivity : undefined;
  const sensSource = sensLive ? sensLive.source : "n/a";
  const sensAsOf = sensLive ? sensLive.as_of : "n/a";
  const signalRows = signals ? [...signals.families.map((r) => signalToCheck(r, signals.as_of)), signalToCheck(signals.verdict, signals.as_of)] : [];
  return (
    <div style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(min(100%, 460px), 1fr))", gap: "8px" }}>
      <div style={{ display: "grid", gap: "8px", alignContent: "start" }}>
        <Panel title="Fair Value - erp_engine FCFF Base Case ▾" menu={[
          { label: "Compare with run…", onSelect: toggle("compare") },
          { label: "Inputs with sources", onSelect: toggle("inputs") },
          { label: "Price graph", command: "GP" },
          { label: "What-if (DCF)", command: "DCF" },
        ]} state={panelState(latest)}>
          <DataTable columns={FV_COLUMNS} rows={fv} caption="Fair value: prior run and current" rowNumberStart={11} emptyMessage="No valuation run for this name" />
          {range && (
            <p className="num" style={{ margin: "2px 8px", color: cssVar("text.secondary") }}>
              Sensitivity range {price(range.lo)} to {price(range.hi)} · source {sensSource} · as of {sensAsOf}
            </p>
          )}
          {open === "compare" && latestBody && (
            <p style={{ margin: "2px 8px", color: cssVar("text.secondary") }}>
              Compared: prior run {latestBody.prior_run_id ?? "none"} against run {latestBody.run_id}. Choosing another prior run needs a runs list route, which is not built yet.
            </p>
          )}
          {open === "inputs" && latestBody && (
            <DataTable columns={INPUT_COLUMNS} rows={fv} caption="Inputs with sources" emptyMessage="No inputs" />
          )}
        </Panel>
        <SensitivityView sens={p.sensitivity} />
        <WaccView wacc={p.wacc} />
        <BeliefPanel belief={p.belief} />
        <InputsPanel rows={p.inputRows ?? []} />
        <DriverPathsPanel drivers={p.drivers} defaults={p.defaults} state={p.drivers === undefined ? { kind: "loading" } : panelState(p.drivers)} />
        {p.defaults && p.defaults.status === "ok" && p.instrumentId !== undefined && (
          <ForecastStatementsPanel instrumentId={p.instrumentId} paths={p.defaults.value.paths} />
        )}
        {p.instrumentId !== undefined && <CompsPanel instrumentId={p.instrumentId} />}
      </div>
      <div style={{ display: "grid", gap: "8px", alignContent: "start" }}>
        <Panel
          title="Audit and Signals ▾"
          menu={[
            { label: "Signal weights", onSelect: () => setAuditNotice("Signal weights: no API route yet (#63), so nothing is shown") },
            { label: "Audit thresholds", onSelect: () => setAuditNotice("Audit thresholds: no API route yet (#64), so nothing is shown") },
          ]}
          state={panelState(p.audit ?? p.signals)}
        >
          <DataTable columns={CHECK_COLUMNS} rows={auditRows} caption="Audit checks" rowNumberStart={21} emptyMessage="No audit rows" />
          <DataTable columns={CHECK_COLUMNS} rows={signalRows} caption="Signals" rowNumberStart={31} emptyMessage="No signals" />
          {auditNotice && <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>{auditNotice}</p>}
        </Panel>
        <Narrative draft={p.draft} runnerDisabled={p.runnerDisabled === true} />
      </div>
      {p.instrumentId !== undefined && (
        <div style={{ gridColumn: "1 / -1" }}>
          <ValExportButtons instrumentId={p.instrumentId} />
        </div>
      )}
      <p style={{ gridColumn: "1 / -1", margin: 0 }}>
        <KeyHints hints={HINTS} />
      </p>
    </div>
  );
}

/** Row commands for 11-19 (fair value), 21-29 (audit), 31-39 (signals): typing NN shows that row's source. */
export function valRowCommands(latest: Val<ValLatest> | undefined): Record<number, Command> {
  const out: Record<number, Command> = {};
  if (latest && (latest.status === "ok" || latest.status === "stale")) {
    latest.value.rows.slice(0, 9).forEach((r, i) => {
      out[11 + i] = { kind: "info", message: `${r.label}: ${r.source} · as of ${r.as_of}` };
    });
  }
  return out;
}

/** One CAGR and one own-history distribution per filing input (spec 12, slice 4a). */
function useInputRows(id: SecId): InputRowData[] {
  const revCagr = useSecData<CagrBody>(id, "val-input-cagr-revenue", (i) => `/api/val/${i}/inputs/revenue/cagr`, TEN_MINUTES);
  const revDist = useSecData<DistBody>(id, "val-input-dist-revenue", (i) => `/api/val/${i}/inputs/revenue/distribution`, TEN_MINUTES);
  const ebitCagr = useSecData<CagrBody>(id, "val-input-cagr-ebit", (i) => `/api/val/${i}/inputs/ebit/cagr`, TEN_MINUTES);
  const ebitDist = useSecData<DistBody>(id, "val-input-dist-ebit", (i) => `/api/val/${i}/inputs/ebit/distribution`, TEN_MINUTES);
  const capexCagr = useSecData<CagrBody>(id, "val-input-cagr-capex", (i) => `/api/val/${i}/inputs/capex/cagr`, TEN_MINUTES);
  const capexDist = useSecData<DistBody>(id, "val-input-dist-capex", (i) => `/api/val/${i}/inputs/capex/distribution`, TEN_MINUTES);
  const daCagr = useSecData<CagrBody>(id, "val-input-cagr-da", (i) => `/api/val/${i}/inputs/da/cagr`, TEN_MINUTES);
  const daDist = useSecData<DistBody>(id, "val-input-dist-da", (i) => `/api/val/${i}/inputs/da/distribution`, TEN_MINUTES);
  const taxCagr = useSecData<CagrBody>(id, "val-input-cagr-tax", (i) => `/api/val/${i}/inputs/tax/cagr`, TEN_MINUTES);
  const taxDist = useSecData<DistBody>(id, "val-input-dist-tax", (i) => `/api/val/${i}/inputs/tax/distribution`, TEN_MINUTES);
  const cagrs: Record<string, Val<CagrBody> | undefined> = { revenue: revCagr, ebit: ebitCagr, capex: capexCagr, da: daCagr, tax: taxCagr };
  const dists: Record<string, Val<DistBody> | undefined> = { revenue: revDist, ebit: ebitDist, capex: capexDist, da: daDist, tax: taxDist };
  return PANEL_INPUTS.map(([key, name]) => ({ key, name, cagr: cagrs[key], dist: dists[key] }));
}

/** VAL: an option shows its valuation (model price, IV, Greeks, curves); an equity shows the equity pipeline. */
export default function ValPage({ route }: PageProps) {
  const sec = route.kind === "security" ? route.sec : "";
  const isOption = occSymbol(sec) !== null;
  const id = useSecurityId(sec);
  const optId = isOption && id.kind === "found" ? String(id.id) : null;
  if (isOption) return optId ? <ContractDetailPanel contractId={optId} view="valuation" title="Contract VAL ▾" /> : <EquityValPage route={route} />;
  return <EquityValPage route={route} />;
}

function EquityValPage({ route }: PageProps) {
  const sec = route.kind === "security" ? route.sec : "";
  const id = useSecurityId(sec);
  const latest = useSecData<ValLatest>(id, "val-latest", (i) => `/api/val/${i}/latest`, TEN_MINUTES);
  const belief = useSecData<Belief>(id, "val-belief", (i) => `/api/val/${i}/belief`, TEN_MINUTES);
  const audit = useSecData<Audit>(id, "val-audit", (i) => `/api/val/${i}/audit`, TEN_MINUTES);
  const drivers = useSecData<{ drivers: DriverSeriesVal[]; as_of?: string | null }>(id, "val-drivers", (i) => `/api/val/${i}/drivers/history`, TEN_MINUTES);
  const defaults = useSecData<DefaultsVal & WaccBody & { as_of?: string | null }>(id, "val-defaults", (i) => `/api/val/${i}/whatif/defaults`, TEN_MINUTES);
  const signals = useSecData<Signals>(id, "val-signals", (i) => `/api/val/${i}/signals`, TEN_MINUTES);
  const draft = useSecData<Draft>(id, "val-draft", (i) => `/api/ai/drafts?subject=${i}&kind=narrative&latest=1`, TEN_MINUTES);
  const inputRows = useInputRows(id);
  const sensitivity = useSecData<SensitivityBody>(id, "val-sensitivity", (i) => `/api/val/${i}/sensitivity`, TEN_MINUTES);
  useRowNumbers(valRowCommands(latest));
  const draftView: Val<Draft> | "none" | undefined =
    draft && draft.status === "unavailable" && draft.reason === "HTTP 404" ? "none" : draft;
  return (
    <ValView
      instrumentId={id.kind === "found" ? id.id : undefined}
      inputRows={inputRows}
      drivers={drivers}
      defaults={defaults}
      latest={latest}
      belief={belief}
      audit={audit}
      signals={signals}
      sensitivity={sensitivity}
      wacc={defaults}
      draft={draftView}
      runnerDisabled={draft?.status === "unavailable" && draft.reason.includes("AI_RUNNER_ENABLED=0")}
    />
  );
}

