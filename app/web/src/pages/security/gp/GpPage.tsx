// Security code GP (price graph): docs/spec/frontend/pages/SEC.md, "GP: Price Graph".
// Keys: L line, K candles. The range is in the URL query (?range=1Y), as commands.md asks.
import { useCallback } from "react";

import type { Val } from "../../../api/val";
import { CandleChart, LineChart, VolumeChart } from "../../../charts";
import { DataTable, KeyHints, Panel, type Column } from "../../../design";
import { price, qty, shortDate } from "../../../format";
import type { PageProps } from "../../../codes/registry";
import { useShellApi } from "../../../shell/context";
import { cssVar } from "../../../theme/tokens";
import { panelState, queryWith, useSecData, useSecurityId, usePageKey } from "../common";
import type { Bar, PriceBars } from "../types";

export const RANGES = ["1M", "3M", "6M", "1Y", "5Y", "Max"] as const;
export type GraphType = "candles" | "line";

const HINTS = [
  { key: "L", text: "line", command: "L" },
  { key: "K", text: "candles", command: "K" },
  { key: "V", text: "volume", command: "V" },
  { key: "11-93", text: "history row", command: "11" },
];

/** Price History shows newest first, rows 11-93 (the MORE step is not built yet). */
export const HISTORY_ROWS = 83;

const plain = (s: string) => s;

export interface GpViewProps {
  data?: Val<PriceBars>;
  type: GraphType;
  range: string;
  sec: string;
  /** Price History shows every stored bar (MORE), not the first HISTORY_ROWS. */
  more?: boolean;
  /** Volume bars under the price chart (URL `vol=1`, key V). */
  volume?: boolean;
  onRange?: (range: string) => void;
  onMore?: () => void;
}

interface HistoryRow {
  date: Val<string>;
  open: Val<string>;
  high: Val<string>;
  low: Val<string>;
  close: Val<string>;
  volume: Val<string>;
}

/** A blank API cell means the provider did not supply it: shown as n/a, never parsed as a number. */
const isBlank = (s: string | null | undefined): boolean => s == null || s.trim() === "";

function cell(source: string, asOf: string, raw: string | null, fmt: (s: string) => string): Val<string> {
  if (raw == null || isBlank(raw)) return { status: "unavailable", reason: "not supplied by the source" };
  return { status: "ok", value: fmt(raw), source, as_of: asOf };
}

function vals(source: string, asOf: string, bar: Bar): HistoryRow {
  return {
    date: { status: "ok", value: shortDate(bar[0]), source, as_of: asOf },
    open: cell(source, asOf, bar[1], price),
    high: cell(source, asOf, bar[2], price),
    low: cell(source, asOf, bar[3], price),
    close: cell(source, asOf, bar[4], price),
    volume: cell(source, asOf, bar[5], qty),
  };
}

const HISTORY_COLUMNS: Column<HistoryRow>[] = [
  { key: "date", label: "Date", field: (r) => r.date, format: plain, align: "left" },
  { key: "open", label: "Open", field: (r) => r.open, format: plain },
  { key: "high", label: "High", field: (r) => r.high, format: plain },
  { key: "low", label: "Low", field: (r) => r.low, format: plain },
  { key: "close", label: "Close", field: (r) => r.close, format: plain },
  { key: "volume", label: "Volume", field: (r) => r.volume, format: plain },
];

export function GpView({ data, type, range, sec, more = false, volume = false, onRange, onMore }: GpViewProps) {
  const body = data && (data.status === "ok" || data.status === "stale") ? data.value : undefined;
  const bars = body ? body.bars : [];
  const empty = body !== undefined && bars.length === 0;
  const state = empty ? { kind: "empty" as const, message: "No price history" } : panelState(data);
  const shown = more ? bars.length : HISTORY_ROWS;
  const history = body ? [...bars].reverse().slice(0, shown).map((b) => vals(body.source, body.as_of, b)) : [];
  // Charts plot only bars with every value they need; a blank value is left out, not plotted as zero.
  const ohlcBars = bars.filter((b) => b.slice(1, 5).every((x) => !isBlank(x)));
  const chartBars = ohlcBars.map((b) => [b[0], b[1], b[2], b[3], b[4]] as [string, string, string, string, string]);
  const linePoints = bars.filter((b) => !isBlank(b[4])).map((b) => [b[0], b[4]] as [string, string]);
  const volumePoints = bars.filter((b) => !isBlank(b[5])).map((b) => [b[0], b[5]] as [string, string]);
  return (
    <div style={{ display: "grid", gap: "8px" }}>
      <Panel
        title={`${sec.split(" ")[0] ?? sec} Price · ${range} ▾`}
        menu={[
          ...RANGES.map((r) => ({ label: r, onSelect: () => onRange?.(r) })),
          { label: "Line", command: "L" },
          { label: "Candles", command: "K" },
          { label: "Show volume", command: "V" },
        ]}
        state={state}
      >
        <nav aria-label="Price range" style={{ display: "flex", gap: "10px", margin: "2px 8px", fontSize: "12px" }}>
          {RANGES.map((r) => (
            <button
              key={r}
              type="button"
              aria-pressed={r === range}
              onClick={() => onRange?.(r)}
              style={{ background: "none", border: 0, font: "inherit", padding: 0, cursor: "pointer", color: cssVar(r === range ? "text.label" : "text.secondary") }}
            >
              {r}
            </button>
          ))}
        </nav>
        {!empty && body && (type === "candles" ? (
          <CandleChart ariaLabel="Price candles" bars={chartBars} yFormat={price} height={260} />
        ) : (
          <LineChart ariaLabel="Price line" series={[{ name: "Close", points: linePoints, colourToken: "chart.s1" }]} xType="time" yFormat={price} height={260} />
        ))}
        {!empty && body && volume && (
          <VolumeChart ariaLabel="Price volume" bars={volumePoints} yFormat={qty} height={90} />
        )}
        {body?.adjusted && <p style={{ margin: "2px 8px", color: cssVar("text.muted") }}>Adjusted for splits and dividends</p>}
      </Panel>
      <Panel title="Price History" menu={[]} state={state}>
        <DataTable columns={HISTORY_COLUMNS} rows={history} caption="Price history, newest first" rowNumberStart={11} emptyMessage="No price history" />
        {body && bars.length > HISTORY_ROWS && !more && (
          <button type="button" onClick={() => onMore?.()} style={{ background: "none", border: 0, font: "inherit", padding: "2px 8px", cursor: "pointer", color: cssVar("text.label") }}>
            MORE
          </button>
        )}
      </Panel>
      <p style={{ margin: 0 }}>
        <KeyHints hints={HINTS} />
      </p>
    </div>
  );
}

export default function GpPage({ route }: PageProps) {
  const sec = route.kind === "security" ? route.sec : "";
  const query = route.kind === "security" ? route.query : "";
  const q = new URLSearchParams(query);
  const range = (RANGES as readonly string[]).includes(q.get("range") ?? "") ? (q.get("range") as string) : "1Y";
  const type: GraphType = q.get("type") === "line" ? "line" : "candles";
  const more = q.get("more") === "1";
  const volume = q.get("vol") === "1";
  const id = useSecurityId(sec);
  const data = useSecData<PriceBars>(id, `gp-prices-${range}`, (i) => `/api/instruments/${i}/prices?range=${range}&max_points=5000`, 10 * 60 * 1000);
  const api = useShellApi();
  const onKey = useCallback(
    (key: string) => {
      if (key === "L") api.setQuery(queryWith(query, "type", "line"));
      if (key === "K") api.setQuery(queryWith(query, "type", null));
      if (key === "V") api.setQuery(queryWith(query, "vol", volume ? null : "1"));
      // 0 resets the view to its defaults (1Y, candles, no volume, first 83 history rows). The graph has no zoom to reset.
      if (key === "0") api.setQuery("");
    },
    [api, query, volume],
  );
  usePageKey(onKey);
  const onRange = useCallback((r: string) => api.setQuery(queryWith(query, "range", r === "1Y" ? null : r)), [api, query]);
  const onMore = useCallback(() => api.setQuery(queryWith(query, "more", "1")), [api, query]);
  return <GpView data={data} type={type} range={range} sec={sec} more={more} volume={volume} onRange={onRange} onMore={onMore} />;
}
