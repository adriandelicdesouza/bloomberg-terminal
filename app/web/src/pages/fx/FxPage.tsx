// FX: FX Research (docs/spec/frontend/pages/FX.md, issue 127). Read-only: no P&L, orders or paper trading (D11).
// The EURUSD candle chart draws the API's bars with its EMA and SMA; no moving average is computed here.
import type { Ledger } from "../../api/schema.gen";
import type { Val } from "../../api/val";
import { CandleChart, Chart, num } from "../../charts";
import { date, fxRate } from "../../format";
import type { MenuItem } from "../../design";
import type { PageProps } from "../../codes/registry";
import { cssVar } from "../../theme/tokens";
import { Cell, MarketPanel, MIN, Table, Text, useBodyLoaded, type Loaded } from "../markets/shared";

export const BAR_SIZES = ["15M", "1H", "4H", "1D"] as const;
export const RANGES = ["1W", "1M", "3M", "1Y"] as const;
export type BarSize = (typeof BAR_SIZES)[number];
export type Range = (typeof RANGES)[number];

/** PROPOSED: GET /api/fx/candles. Points are [t, value] pairs as the API gives them. */
export interface CandleBody {
  status?: string | null;
  reason?: string | null;
  as_of?: string | null;
  bars: [string, string, string, string, string][]; // [t, o, h, l, c]
  ema: [string, string][];
  sma: [string, string][];
}

/**
 * PROPOSED row shape. schema.gen.ts types the ledger rows as Record<string, unknown> because the backend
 * route (GET /api/fx/ledger) has no row model. Replace with the generated row type when the backend adds one.
 */
export interface LedgerRow {
  run_id: Val<string>;
  stage: Val<string>;
  test_block: Val<string>;
  logloss_vs_base: Val<string>;
  brier_vs_base: Val<string>;
  status: Val<string>;
  recorded_at: Val<string>;
}
/** The ledger body from schema.gen.ts (status, reason, as_of) with the PROPOSED rows above. */
export type LedgerBody = Omit<Ledger, "rows"> & { rows: LedgerRow[] };
/**
 * PROPOSED: GET /api/fx/status is typed in schema.gen.ts as Status, whose fields are all Record<string, unknown>.
 * Replace with the generated type when the backend types each field.
 */
export interface StoreBody {
  status?: string | null;
  reason?: string | null;
  first_bar: Val<string>;
  last_bar: Val<string>;
  bars: Val<string>;
  gaps_repaired: Val<string>;
  gaps_open: Val<string>;
  last_pull: Val<string>;
  next_pull: Val<string>;
  source: Val<string>;
}

/** PROPOSED: GET /api/fx/diagnostics. Stored research values only; the page computes nothing. */
export interface DiagHorizon {
  horizon: string;
  beats: number;
  scored: number;
  bar: number;
  bar_of: number;
  passes_bar: boolean;
  run: number | null;
  ece: string | null;
  reliability: { mean_p: string; freq: string; n: number }[];
  regimes: Record<string, unknown> | null;
  missing: Record<string, string>;
}
export interface DiagBody {
  status?: string | null;
  reason?: string | null;
  as_of?: string | null;
  bar: { beats: number; of: number };
  stages: { stage: string; runs: number; horizons: DiagHorizon[] }[];
}

/** Reliability diagram option: the stored bins as points, against the 45-degree diagonal (perfect calibration). */
export function reliabilityOption(h: DiagHorizon): Record<string, unknown> {
  const pts = h.reliability.map((b) => [num(b.mean_p), num(b.freq), b.n]);
  return {
    tooltip: {
      trigger: "item",
      formatter: (p: { value: [number, number, number] }) => `p ${p.value[0].toFixed(3)} · freq ${p.value[1].toFixed(3)} · n ${p.value[2]}`,
    },
    xAxis: { type: "value", min: 0, max: 1, name: "Mean predicted p" },
    yAxis: { type: "value", min: 0, max: 1, name: "Observed frequency" },
    series: [
      { name: "Perfect calibration", type: "line", data: [[0, 0], [1, 1]], showSymbol: false, lineStyle: { type: "dashed" } },
      { name: "Model", type: "scatter", data: pts, symbolSize: 8 },
    ],
  };
}

export function reliabilityTable(h: DiagHorizon) {
  return {
    columns: ["Mean p", "Frequency", "n"],
    rows: h.reliability.map((b) => [b.mean_p, b.freq, String(b.n)]),
  };
}

export function DiagnosticsPanel({ body }: { body: DiagBody }) {
  const rows = body.stages.flatMap((s) => s.horizons.map((h) => ({ stage: s.stage, h })));
  if (rows.length === 0) return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>No scored runs yet</p>;
  const withCurve = rows.find((r) => r.h.reliability.length > 0);
  return (
    <div>
      <Table
        caption="Pass bar and calibration"
        head={["Stage", "Horizon", `Beats (bar ${body.bar.beats}/${body.bar.of})`, "Bar", "ECE", "Regimes"]}
      >
        {rows.map(({ stage, h }) => (
          <tr key={`${stage}-${h.horizon}`}>
            <Text>{stage}</Text>
            <Text>{h.horizon}</Text>
            <Text>{`${h.beats}/${h.scored}`}</Text>
            <Text>{h.passes_bar ? "met" : "not met"}</Text>
            <Text>{h.ece ?? `n/a (${h.missing.ece ?? "unavailable"})`}</Text>
            <Text>{h.regimes ? JSON.stringify(h.regimes) : `n/a (${h.missing.regimes ?? "unavailable"})`}</Text>
          </tr>
        ))}
      </Table>
      {withCurve ? (
        <Chart
          ariaLabel={`Reliability diagram, ${withCurve.stage} ${withCurve.h.horizon}, latest run`}
          height={260}
          option={reliabilityOption(withCurve.h)}
          table={reliabilityTable(withCurve.h)}
        />
      ) : (
        <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>Reliability curve unavailable: no stored bins</p>
      )}
    </div>
  );
}

const signed = (s: string) => (s.startsWith("-") ? s : `+${s}`);

export function LedgerTable({ body }: { body: LedgerBody }) {
  if (body.rows.length === 0) return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>No ledger rows yet</p>;
  return (
    <Table caption="Research ledger" head={["Run", "Stage", "Test Block", "LL vs Base", "Brier vs Base", "Status", "Date"]}>
      {body.rows.map((r, i) => (
        <tr key={i}>
          <Text>{"value" in r.run_id ? r.run_id.value : "n/a"}</Text>
          <Cell v={r.stage} fmt={(s) => s} />
          <Cell v={r.test_block} fmt={(s) => s} />
          <Cell v={r.logloss_vs_base} fmt={signed} />
          <Cell v={r.brier_vs_base} fmt={signed} />
          <Cell v={r.status} fmt={(s) => s} />
          <Cell v={r.recorded_at} fmt={date} />
        </tr>
      ))}
    </Table>
  );
}

export function StoreTable({ body }: { body: StoreBody }) {
  const rows: [string, Val<string>, (s: string) => string][] = [
    ["First bar", body.first_bar, (s) => s],
    ["Last bar", body.last_bar, (s) => s],
    ["Bars stored", body.bars, (s) => s],
    ["Gaps (repaired / open)", body.gaps_repaired, (s) => s],
    ["Last pull", body.last_pull, (s) => s],
    ["Next pull", body.next_pull, (s) => s],
    ["Source", body.source, (s) => s],
  ];
  return (
    <table style={{ width: "100%" }}>
      <caption className="sr-only">Data store</caption>
      <tbody>
        {rows.map(([label, v, fmt], i) => (
          <tr key={label}>
            <th scope="row" style={{ textAlign: "left", color: cssVar("text.label"), fontWeight: 400, padding: "1px 8px" }}>
              {String(41 + i).padStart(2, "0")}) {label}
            </th>
            <Cell v={v} fmt={fmt} />
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function candleMenu(bars: BarSize, range: Range): MenuItem[] {
  return [
    ...BAR_SIZES.map((b) => ({ label: `Bars: ${b}${b === bars ? " (current)" : ""}`, command: `BARS ${b}` })),
    ...RANGES.map((r) => ({ label: `Range: ${r}${r === range ? " (current)" : ""}`, command: `RANGE ${r}` })),
  ];
}

export function FxView({
  candles = { kind: "loading" },
  ledger,
  store,
  diagnostics = { kind: "loading" },
  bars = "1H",
  range = "1M",
  resetKey = "0",
}: {
  candles?: Loaded<CandleBody>;
  ledger: Loaded<LedgerBody>;
  store: Loaded<StoreBody>;
  diagnostics?: Loaded<DiagBody>;
  bars?: BarSize;
  range?: Range;
  resetKey?: string;
}) {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
      <div style={{ flex: "3 1 560px" }}>
        <MarketPanel title={`EURUSD ${bars} - EMA 20 / SMA 50`} menu={candleMenu(bars, range)} load={candles}>
          {(b) => (
            <CandleChart
              key={resetKey}
              ariaLabel={`EURUSD ${bars} candles with EMA 20 and SMA 50`}
              height={300}
              bars={b.bars}
              yFormat={(s) => fxRate(s, "EURUSD")}
              overlays={[
                { name: "EMA 20", points: b.ema, colourToken: "chart.s1" },
                { name: "SMA 50", points: b.sma, colourToken: "chart.s3", style: "dashed" },
              ]}
              state={b.bars.length ? { kind: "default" } : { kind: "empty", message: "No bars stored yet" }}
            />
          )}
        </MarketPanel>
      </div>
      <div style={{ flex: "3 1 560px" }}>
        <MarketPanel title="Research Ledger - Walk-Forward Runs" load={ledger}>
          {(b) => <LedgerTable body={b} />}
        </MarketPanel>
      </div>
      <div style={{ flex: "3 1 560px" }}>
        <MarketPanel title="Calibration & Pass-Bar" load={diagnostics}>
          {(b) => <DiagnosticsPanel body={b} />}
        </MarketPanel>
      </div>
      <div style={{ flex: "2 1 320px" }}>
        <MarketPanel title="Data Store" load={store}>
          {(b) => <StoreTable body={b} />}
        </MarketPanel>
      </div>
    </div>
  );
}

const pickOf = <T extends string>(list: readonly T[], v: string | null, fallback: T): T =>
  list.find((x) => x === v) ?? fallback;

/** Page keys B and 0 and the BARS / RANGE words are commands that set the query (codes.ts). Page key 0 sets
 *  `z`, a new value each time, and the chart remounts so its zoom returns to the default window. */
export default function FxPage({ route }: PageProps) {
  const params = new URLSearchParams(route.kind === "global" ? route.query : "");
  const bars = pickOf(BAR_SIZES, params.get("bars"), "1H");
  const range = pickOf(RANGES, params.get("range"), "1M");
  const resetKey = params.get("z") ?? "0";
  const candles = useBodyLoaded<CandleBody>(
    `fx-candles-${bars}-${range}`,
    `/api/fx/candles?pair=EURUSD&bars=${bars}&range=${range}&ema=20&sma=50&max_points=5000`,
    { staleTime: MIN },
  );
  const ledger = useBodyLoaded<LedgerBody>("fx-ledger", "/api/fx/ledger", { staleTime: MIN });
  const store = useBodyLoaded<StoreBody>("fx-status", "/api/fx/status", { staleTime: MIN, refetchInterval: 5 * MIN });
  const diagnostics = useBodyLoaded<DiagBody>("fx-diagnostics", "/api/fx/diagnostics", { staleTime: MIN });
  return (
    <>
      <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>FX research: read only. B bars · 0 reset.</p>
      <FxView candles={candles} ledger={ledger} store={store} diagnostics={diagnostics} bars={bars} range={range} resetKey={resetKey} />
    </>
  );
}
