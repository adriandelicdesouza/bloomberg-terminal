// PORT tab 2: Statistics (returns, risk, drawdown, SPY beta and correlation, holdings correlation).
// Route: GET /api/pf/statistics?rf=. Every value is a Val from the API: shown with its basis, or n/a with the reason.
import { useQuery } from "@tanstack/react-query";

import { getJson } from "../../api/client";
import type { Val } from "../../api/val";
import { Panel, ValueCell, type PanelState } from "../../design";
import { compareDecimal } from "../../format";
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
    <Panel title="Correlation matrix (daily returns) ▾" state={state} flex="999 1 560px">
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
          <table style={{ width: "100%", tableLayout: "fixed", borderCollapse: "collapse", fontSize: "11px" }}>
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

export function StatsTab() {
  const [rf] = useQueryParam("rf", "0");
  const [heatRaw, setHeat] = useQueryParam("heat", "0");
  const heat = heatRaw === "1";
  const stats = useQuery({
    queryKey: ["pf", "statistics", rf],
    queryFn: () => getJson<StatisticsResponse>(`/api/pf/statistics?rf=${encodeURIComponent(rf)}`),
    refetchInterval: REFRESH_MS,
  });
  const state = queryState(stats);
  return (
    <div style={{ display: "flex", gap: "8px", flexWrap: "wrap", padding: "8px", maxWidth: "100%", boxSizing: "border-box", overflowX: "hidden" }}>
      <StatisticsPanel state={state} data={stats.data} />
      <div style={{ flex: "1 1 260px", display: "flex", flexDirection: "column", gap: "8px" }}>
        <BenchmarkPanel state={state} data={stats.data} />
      </div>
      <CorrelationPanel state={state} data={stats.data} heat={heat} onToggleHeat={() => setHeat(heat ? "0" : "1")} />
    </div>
  );
}
