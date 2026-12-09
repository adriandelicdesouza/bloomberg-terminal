// PORT tab 2: Statistics (returns, risk, drawdown, SPY beta and correlation, holdings correlation).
// Route: GET /api/pf/statistics?rf=. Every value is a Val from the API: shown with its basis, or n/a with the reason.
import { useQuery } from "@tanstack/react-query";

import { getJson } from "../../api/client";
import type { Val } from "../../api/val";
import { type Column, DataTable, Panel, ValueCell, type PanelState } from "../../design";
import { useQueryParam } from "../../shell/context";
import { cssVar } from "../../theme/tokens";
import { queryState } from "../shared/data";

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
  benchmark: { symbol: string; overlap_days: number; correlation: Val<string>; beta: Val<string> } | null;
  correlation: { symbols: { id: string; name: string }[]; matrix: Val<string>[][]; reason: string | null } | null;
  note?: string;
}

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

interface CorrelationRow {
  name: string;
  cells: Val<string>[];
}

export function CorrelationPanel({ state, data }: { state: PanelState; data?: StatisticsResponse }) {
  const c = data?.correlation;
  const rows: CorrelationRow[] = c ? c.symbols.map((s, i) => ({ name: s.name, cells: c.matrix[i] ?? [] })) : [];
  const columns: Column<CorrelationRow>[] = c
    ? [
        { key: "name", label: "Holding", field: (r) => ({ status: "ok", value: r.name, source: "", as_of: "" }), format: plainText, align: "left" },
        ...c.symbols.map((s, j) => ({
          key: `c${s.id}`,
          label: s.name,
          field: (r: CorrelationRow) => r.cells[j] ?? { status: "unavailable" as const, reason: "no value" },
          format: plainText,
          align: "right" as const,
        })),
      ]
    : [];
  return (
    <Panel title="Correlation matrix (daily returns) ▾" state={state} flex="999 1 560px">
      {data && c && c.symbols.length === 0 && <Muted text={c.reason ?? "No holdings with stored prices"} />}
      {data && c && c.symbols.length > 0 && (
        <DataTable caption="Correlation matrix of daily returns" columns={columns} rows={rows} emptyMessage="No holdings" />
      )}
    </Panel>
  );
}

export function StatsTab() {
  const [rf] = useQueryParam("rf", "0");
  const stats = useQuery({
    queryKey: ["pf", "statistics", rf],
    queryFn: () => getJson<StatisticsResponse>(`/api/pf/statistics?rf=${encodeURIComponent(rf)}`),
    refetchInterval: REFRESH_MS,
  });
  const state = queryState(stats);
  return (
    <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "8px" }}>
      <StatisticsPanel state={state} data={stats.data} />
      <div style={{ flex: "1 1 260px", display: "flex", flexDirection: "column", gap: "8px" }}>
        <BenchmarkPanel state={state} data={stats.data} />
      </div>
      <CorrelationPanel state={state} data={stats.data} />
    </div>
  );
}
