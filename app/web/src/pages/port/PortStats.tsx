// PORT tab 2: Statistics (returns, risk, drawdown, SPY beta and correlation, holdings correlation).
// Route: GET /api/pf/statistics?rf=. Every value is a Val from the API: shown with its basis, or n/a with the reason.
import { useQuery } from "@tanstack/react-query";

import { getJson } from "../../api/client";
import type { Val } from "../../api/val";
import { LineChart } from "../../charts";
import { DataTable, Panel, ValueCell, type Column, type PanelState } from "../../design";
import { compareDecimal } from "../../format";
import { useQueryParam } from "../../shell/context";
import { cssVar } from "../../theme/tokens";
import { asVal, queryState } from "../shared/data";

const REFRESH_MS = 60_000;

export interface MetricRow {
  key: string;
  label: string;
  unit: "%" | "x";
  value: Val<string>;
}

export interface StatisticsResponse {
  status: "ok" | "unavailable";
  reason?: string | null;
  rf_annual: string;
  as_of: string | null;
  window: { start: string; end: string; observations: number } | null;
  metrics: MetricRow[];
  drawdown: { max: Val<string>; peak: string; trough: string; current: Val<string> } | null;
  rf_source?: string;
  lookback?: string;
  benchmark: {
    symbol: string;
    overlap_days: number;
    correlation: Val<string>;
    beta: Val<string>;
    alpha?: Val<string>;
    tracking_error?: Val<string>;
    information_ratio?: Val<string>;
  } | null;
  equity?: { date: string; portfolio: string; benchmark: string | null }[];
  drawdown_series?: { date: string; value: string }[];
  attribution?: {
    basis: string;
    by_sector: AttributionRow[];
    by_security: AttributionRow[];
    skipped: string[];
  };
  correlation: { symbols: { id: string; name: string }[]; matrix: Val<string>[][]; reason: string | null } | null;
  note?: string;
}

export interface AttributionRow {
  name: string;
  pnl_usd: Val<string>;
  share_pct: Val<string>;
}

export const LOOKBACKS = ["all", "1m", "3m", "6m", "ytd", "1y"] as const;

const percentText = (s: string) => `${s}%`;
const plainText = (s: string) => s;

function Muted({ text }: { text: string }) {
  return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>{text}</p>;
}

export function StatisticsPanel({ state, data }: { state: PanelState; data?: StatisticsResponse }) {
  return (
    <Panel title="Statistics ▾" state={state} flex="999 1 560px">
      {data && data.status === "unavailable" && <Muted text={data.reason ?? "Statistics unavailable"} />}
      {data && data.status === "ok" && (
        <>
          {data.window && (
            <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>
              {data.window.observations} daily returns, {data.window.start} to {data.window.end} · risk-free {data.rf_annual} · {data.note}
            </p>
          )}
          <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px" }}>
            <caption className="sr-only">Portfolio statistics</caption>
            <tbody>
              {data.metrics.map((m) => (
                <tr key={m.key}>
                  <td style={{ padding: "1px 8px", color: cssVar("text.label") }}>{m.label}</td>
                  <td style={{ padding: "1px 8px", textAlign: "right" }}>
                    <ValueCell value={m.value} format={m.unit === "%" ? percentText : plainText} />
                  </td>
                </tr>
              ))}
              {data.drawdown && (
                <>
                  <tr>
                    <td style={{ padding: "1px 8px", color: cssVar("text.label") }}>Maximum drawdown</td>
                    <td style={{ padding: "1px 8px", textAlign: "right" }}>
                      <ValueCell value={data.drawdown.max} format={percentText} />
                    </td>
                  </tr>
                  <tr>
                    <td style={{ padding: "1px 8px", color: cssVar("text.label") }}>Peak to trough</td>
                    <td style={{ padding: "1px 8px", textAlign: "right" }}>
                      {data.drawdown.peak} to {data.drawdown.trough}
                    </td>
                  </tr>
                  <tr>
                    <td style={{ padding: "1px 8px", color: cssVar("text.label") }}>Current drawdown</td>
                    <td style={{ padding: "1px 8px", textAlign: "right" }}>
                      <ValueCell value={data.drawdown.current} format={percentText} />
                    </td>
                  </tr>
                </>
              )}
            </tbody>
          </table>
        </>
      )}
    </Panel>
  );
}

export function BenchmarkPanel({ state, data }: { state: PanelState; data?: StatisticsResponse }) {
  const b = data?.benchmark;
  return (
    <Panel title={`Against ${b?.symbol ?? "SPY"} ▾`} state={state} flex="1 1 260px">
      {data && !b && <Muted text="No benchmark prices stored yet" />}
      {b && (
        <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px" }}>
          <caption className="sr-only">Beta and correlation against the benchmark</caption>
          <tbody>
            <tr>
              <td style={{ padding: "1px 8px", color: cssVar("text.label") }}>Beta</td>
              <td style={{ padding: "1px 8px", textAlign: "right" }}>
                <ValueCell value={b.beta} format={plainText} />
              </td>
            </tr>
            <tr>
              <td style={{ padding: "1px 8px", color: cssVar("text.label") }}>Correlation</td>
              <td style={{ padding: "1px 8px", textAlign: "right" }}>
                <ValueCell value={b.correlation} format={plainText} />
              </td>
            </tr>
            {b.alpha && (
              <tr>
                <td style={{ padding: "1px 8px", color: cssVar("text.label") }}>Alpha (annualised)</td>
                <td style={{ padding: "1px 8px", textAlign: "right" }}>
                  <ValueCell value={b.alpha} format={percentText} />
                </td>
              </tr>
            )}
            {b.tracking_error && (
              <tr>
                <td style={{ padding: "1px 8px", color: cssVar("text.label") }}>Tracking error</td>
                <td style={{ padding: "1px 8px", textAlign: "right" }}>
                  <ValueCell value={b.tracking_error} format={percentText} />
                </td>
              </tr>
            )}
            {b.information_ratio && (
              <tr>
                <td style={{ padding: "1px 8px", color: cssVar("text.label") }}>Information ratio</td>
                <td style={{ padding: "1px 8px", textAlign: "right" }}>
                  <ValueCell value={b.information_ratio} format={plainText} />
                </td>
              </tr>
            )}
            <tr>
              <td style={{ padding: "1px 8px", color: cssVar("text.muted") }}>Shared days</td>
              <td style={{ padding: "1px 8px", textAlign: "right", color: cssVar("text.muted") }}>{b.overlap_days}</td>
            </tr>
          </tbody>
        </table>
      )}
    </Panel>
  );
}

/** Equity curve (portfolio and benchmark, both rebased to 100) and the drawdown below it. */
export function PerformanceCharts({ state, data }: { state: PanelState; data?: StatisticsResponse }) {
  const eq = data?.equity ?? [];
  const dd = data?.drawdown_series ?? [];
  const bench = data?.benchmark?.symbol;
  const hasBench = eq.some((p) => p.benchmark !== null);
  const series = [
    { name: "Portfolio", points: eq.map((p) => [p.date, p.portfolio] as [string, string]), colourToken: "chart.s1" as const, width: 2 },
    ...(hasBench ? [{ name: bench ?? "Benchmark", points: eq.filter((p) => p.benchmark !== null).map((p) => [p.date, p.benchmark as string] as [string, string]), colourToken: "chart.s3" as const }] : []),
  ];
  return (
    <Panel title="Equity curve and drawdown ▾" state={state} flex="1 1 100%" chart>
      {data && data.status === "ok" && eq.length > 1 && (
        <>
          <LineChart ariaLabel="Equity curve, rebased to 100" height={220} series={series} xType="time" yFormat={(v) => v} yName="Index (start = 100)" />
          <LineChart
            ariaLabel="Drawdown"
            height={140}
            series={[{ name: "Drawdown %", points: dd.map((p) => [p.date, p.value] as [string, string]), colourToken: "chart.s4" }]}
            xType="time"
            yFormat={(v) => `${v}%`}
            yName="Drawdown %"
          />
          {!hasBench && <Muted text="No benchmark prices stored, so only the portfolio line is shown" />}
        </>
      )}
    </Panel>
  );
}

const attributionColumns: Column<AttributionRow>[] = [
  { key: "name", label: "Name", field: (r) => asVal(r.name), format: (x) => x, align: "left", sortable: true, sortAs: "text" },
  { key: "pnl", label: "P&L USD", field: (r) => r.pnl_usd, format: (x) => x, colour: "sign", sortable: true },
  { key: "share", label: "Share of gross", field: (r) => r.share_pct, format: percentText, sortable: true },
];

export function AttributionPanel({ state, data }: { state: PanelState; data?: StatisticsResponse }) {
  const a = data?.attribution;
  return (
    <Panel title="P&L attribution ▾" state={state} flex="1 1 100%">
      {a && (
        <>
          <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>{a.basis}</p>
          <div style={{ display: "flex", gap: "8px", flexWrap: "wrap" }}>
            <div style={{ flex: "1 1 300px" }}>
              <DataTable caption="P&L by sector" columns={attributionColumns} rows={a.by_sector} sort={{ key: "pnl", dir: "desc" }} emptyMessage="No open positions with a mark" />
            </div>
            <div style={{ flex: "1 1 300px" }}>
              <DataTable caption="P&L by security" columns={attributionColumns} rows={a.by_security} sort={{ key: "pnl", dir: "desc" }} emptyMessage="No open positions with a mark" />
            </div>
          </div>
          {a.skipped.length > 0 && <Muted text={`No mark, left out: ${a.skipped.join(", ")}`} />}
        </>
      )}
    </Panel>
  );
}

/** Tint for a correlation: green for positive, red for negative. Strength steps with |value|
 *  (compared as decimal strings, never converted to numbers). The diagonal is not tinted. */
export function heatBackground(value: string): string | undefined {
  const sign = compareDecimal(value, "0");
  if (sign === 0) return undefined;
  const magnitude = compareDecimal(value, "0") > 0 ? value : value.replace(/^-/, "");
  const steps: [string, number][] = [["0.25", 0.15], ["0.5", 0.3], ["0.75", 0.45]];
  let strength = 0.6;
  for (const [limit, s] of steps) {
    if (compareDecimal(magnitude, limit) <= 0) {
      strength = s;
      break;
    }
  }
  const token = sign > 0 ? "text.up" : "text.down";
  return `color-mix(in srgb, ${cssVar(token)} ${Math.round(strength * 100)}%, transparent)`;
}

export function CorrelationPanel({
  state,
  data,
  heat = false,
  onToggleHeat,
}: {
  state: PanelState;
  data?: StatisticsResponse;
  heat?: boolean;
  onToggleHeat?: () => void;
}) {
  const c = data?.correlation;
  // Fixed layout: the matrix fits the panel width and never scrolls sideways.
  return (
    <Panel title="Correlation matrix (daily returns) ▾" state={state} flex="1 1 100%">
      {onToggleHeat && (
        <button
          type="button"
          aria-pressed={heat}
          onClick={onToggleHeat}
          style={{ margin: "2px 8px", background: "none", border: 0, font: "inherit", padding: 0, cursor: "pointer", color: cssVar(heat ? "text.label" : "text.secondary") }}
        >
          Colour matrix: {heat ? "on" : "off"}
        </button>
      )}
      {data && c && c.symbols.length === 0 && <Muted text={c.reason ?? "No holdings with stored prices"} />}
      {data && c && c.symbols.length > 0 && (
        <div style={{ maxWidth: "100%", overflow: "hidden" }}>
          <table style={{ width: "100%", tableLayout: "fixed", borderCollapse: "collapse", fontSize: "13px" }}>
            <caption className="sr-only">Correlation matrix of daily returns</caption>
            <thead>
              <tr>
                <th style={{ width: "10%", textAlign: "left", fontWeight: 400, color: cssVar("text.label") }}>Holding</th>
                {c.symbols.map((s) => (
                  <th key={s.id} title={s.name} style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", padding: "1px 2px", fontWeight: 400, color: cssVar("text.label") }}>
                    {s.name}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {c.symbols.map((row, i) => (
                <tr key={row.id}>
                  <td title={row.name} style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap", padding: "1px 4px" }}>
                    {row.name}
                  </td>
                  {(c.matrix[i] ?? []).map((cell, j) => {
                    const bg = heat && i !== j && cell.status === "ok" ? heatBackground(cell.value) : undefined;
                    return (
                      <td key={j} style={{ padding: "1px 2px", textAlign: "right", background: bg, overflow: "hidden" }}>
                        <ValueCell value={cell} format={plainText} />
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}

function Select({ label, value, options, onChange }: { label: string; value: string; options: readonly string[]; onChange: (v: string) => void }) {
  return (
    <label style={{ color: cssVar("text.label"), fontSize: "12px" }}>
      {label}{" "}
      <select aria-label={label} value={value} onChange={(e) => onChange(e.target.value)} style={{ font: "inherit" }}>
        {options.map((o) => (
          <option key={o} value={o}>
            {o}
          </option>
        ))}
      </select>
    </label>
  );
}

const BENCHMARKS = ["SPY", "QQQ", "IWM", "AGG"] as const;
const RF_CHOICES = ["ust10", "0", "0.02", "0.04", "0.05"] as const;

export function StatsTab() {
  const [rf, setRf] = useQueryParam("rf", "ust10");
  const [lookback, setLookback] = useQueryParam("lookback", "all");
  const [benchmark, setBenchmark] = useQueryParam("bench", "SPY");
  const [heatRaw, setHeat] = useQueryParam("heat", "0");
  const heat = heatRaw === "1";
  const stats = useQuery({
    queryKey: ["pf", "statistics", rf, lookback, benchmark],
    queryFn: () =>
      getJson<StatisticsResponse>(`/api/pf/statistics?rf=${encodeURIComponent(rf)}&lookback=${encodeURIComponent(lookback)}&benchmark=${encodeURIComponent(benchmark)}`),
    refetchInterval: REFRESH_MS,
  });
  const state = queryState(stats);
  return (
    <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "8px", maxWidth: "100%", boxSizing: "border-box", overflowX: "hidden" }}>
      <div style={{ flex: "1 1 100%", display: "flex", gap: "16px", flexWrap: "wrap" }}>
        <Select label="Risk-free" value={rf} options={RF_CHOICES} onChange={setRf} />
        <Select label="Lookback" value={lookback} options={LOOKBACKS} onChange={setLookback} />
        <Select label="Benchmark" value={benchmark} options={BENCHMARKS} onChange={setBenchmark} />
        {stats.data?.rf_source && <span style={{ color: cssVar("text.muted"), fontSize: "12px" }}>Risk-free source: {stats.data.rf_source}</span>}
      </div>
      <PerformanceCharts state={state} data={stats.data} />
      <StatisticsPanel state={state} data={stats.data} />
      <div style={{ flex: "1 1 260px", display: "flex", flexDirection: "column", gap: "8px" }}>
        <BenchmarkPanel state={state} data={stats.data} />
      </div>
      <AttributionPanel state={state} data={stats.data} />
      <CorrelationPanel state={state} data={stats.data} heat={heat} onToggleHeat={() => setHeat(heat ? "0" : "1")} />
    </div>
  );
}
