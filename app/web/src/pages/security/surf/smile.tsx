// SURF 3.3 Smile, 3.4 Term and 3.5 Skew (SEC-SURF.md, "Sub-tabs"). Series are the API's own points: a point
// whose Val is not ok or stale is left out of the chart and shows n/a in the table. Nothing is interpolated.
import { Curve, LineChart } from "../../../charts";
import type { CurveSeries, LineSeries } from "../../../charts";
import { fromWire } from "../../../api/val";
import type { Val } from "../../../api/val";
import { DataTable, Panel, type Column, type PanelState } from "../../../design";
import { date, ivPct } from "../../../format";
import { text } from "../shared/state";
import type { ExpectedMoveResponse, SkewResponse, SmileResponse, TermResponse } from "../shared/types";
import { responseState } from "./tables";

type Wire = Parameters<typeof fromWire>[0];
const val = (v: Wire): Val => fromWire(v) as Val;
const usable = (v: Val): string | null => (v.status === "ok" || v.status === "stale" ? String(v.value) : null);

const TERM_TOKENS = ["chart.s1", "chart.s2", "chart.s3", "chart.s4"] as const;
const STYLES = ["solid", "dashed", "dotted", "dashed"] as const;
const iv = (s: string) => ivPct(s);
const ivSigned = (s: string) => ivPct(s, 1, true);

/** "80%" -> "80" when the axis is moneyness; delta labels ("10P") stay categories. */
export function moneynessX(label: string): string | null {
  return /^\d+(\.\d+)?%$/.test(label) ? label.slice(0, -1) : null;
}

/** Smile lines for up to 4 terms (the chosen one plus 3 comparisons), x axis = the API's buckets in order.
 *  The chosen term's stored quotes are dots on top of its fitted line. */
export function smileSeries(data: SmileResponse): LineSeries[] {
  const lines: LineSeries[] = data.terms.slice(0, 4).map((t, i) => ({
    name: t.label,
    colourToken: TERM_TOKENS[i] ?? "chart.s1",
    style: STYLES[i] ?? "solid",
    points: t.points.flatMap((p): [string, string][] => {
      const y = usable(val(p.iv));
      return y === null ? [] : [[moneynessX(p.x_label) ?? p.x_label, y]];
    }),
  }));
  const first = data.terms[0];
  if (first && first.quotes?.length) {
    lines.push({
      name: `${first.label} quotes`,
      colourToken: "chart.s1",
      dots: true,
      points: first.quotes.flatMap((q): [string, string][] => {
        const y = usable(val(q.iv));
        return y === null ? [] : [[String(q.x), y]];
      }),
    });
  }
  return lines;
}

/** The quote IV at this x label (percent of forward). */
function quoteAt(term: SmileResponse["terms"][number] | undefined, x: string): Val {
  const hit = term?.quotes?.find((q) => `${q.x}%` === x);
  return hit ? val(hit.iv) : ({ status: "unavailable", reason: "no quote stored at this point" } as Val);
}

interface SmileRow {
  x: string;
  ivs: Val[];
}

export function smileRows(data: SmileResponse): SmileRow[] {
  const labels = [...new Set(data.terms.flatMap((t) => t.points.map((p) => p.x_label)))];
  return labels.map((x) => ({ x, ivs: data.terms.map((t) => { const p = t.points.find((q) => q.x_label === x); return p ? val(p.iv) : ({ status: "unavailable", reason: "not stored for this term" } as Val); }) }));
}

export function SmilePanel({ state, data, expiryLabel }: { state: PanelState; data: SmileResponse | undefined; expiryLabel: string }) {
  const s = responseState(data, state);
  const series = data ? smileSeries(data) : [];
  const has = series.some((x) => x.points.length > 0);
  const numeric = !!data?.terms.some((t) => t.points.some((p) => moneynessX(p.x_label) !== null));
  return (
    <Panel title={`Smile · ${expiryLabel} ▾`} state={s} flex="3 1 560px" chart>
      {s.kind === "default" && data && (
        <>
          <LineChart ariaLabel="Implied volatility smile" height={300} series={series} xType={numeric ? "value" : "category"} yFormat={iv} state={has ? { kind: "default" } : { kind: "empty", message: "No smile stored for these terms" }} />
          {data.terms.filter((t) => t.reason).map((t) => (
            <p key={t.label} style={{ margin: "2px 8px" }}>{t.label}: {t.reason}</p>
          ))}
        </>
      )}
    </Panel>
  );
}

export function SmileTablePanel({ state, data }: { state: PanelState; data: SmileResponse | undefined }) {
  const s = responseState(data, state);
  const rows = data ? smileRows(data) : [];
  const cols: Column<SmileRow>[] = [
    { key: "x", label: rows.some((r) => moneynessX(r.x) !== null) ? "Moneyness" : "Delta", field: (r) => text(r.x), format: (v) => v, align: "left", colour: "none" },
    ...(data?.terms ?? []).map((t, i): Column<SmileRow> => ({ key: `t${i}`, label: `${t.label} IV %`, field: (r) => r.ivs[i] ?? ({ status: "unavailable", reason: "not stored for this term" } as Val), format: iv })),
    { key: "quote", label: "Quote IV %", field: (r) => quoteAt(data?.terms[0], r.x), format: iv },
  ];
  return (
    <Panel title="Smile Table ▾" state={s} flex="2 1 380px">
      {s.kind === "default" && data && <DataTable columns={cols} rows={rows} caption="Smile IV by delta and term" />}
    </Panel>
  );
}

/** Large ATM term structure. Points with no years or no usable IV are omitted from the plot. */
export function termCurves(data: TermResponse): CurveSeries[] {
  const points = data.term.flatMap((p): [string, string, string][] => {
    const y = usable(val(p.iv));
    return y === null || p.years == null ? [] : [[p.tenor, p.years, y]];
  });
  return [{ name: "ATM IV", colourToken: "chart.s4", points }];
}

export function TermLargePanel({ state, data }: { state: PanelState; data: TermResponse | undefined }) {
  const s = responseState(data, state);
  const curves = data ? termCurves(data) : [];
  const has = (curves[0]?.points.length ?? 0) > 0;
  return (
    <Panel title="Term Structure · ATM ▾" state={s} flex="3 1 560px" chart>
      {s.kind === "default" && data && <Curve ariaLabel="ATM implied volatility by tenor" height={300} curves={curves} yFormat={iv} state={has ? { kind: "default" } : { kind: "empty", message: "No term structure stored" }} />}
    </Panel>
  );
}

type MoveRow = ExpectedMoveResponse["rows"][number];

export function ExpectedMovePanel({ state, data }: { state: PanelState; data: ExpectedMoveResponse | undefined }) {
  const s = responseState(data, state);
  const cols: Column<MoveRow>[] = [
    { key: "expiry", label: "Expiry", field: (r) => text(r.expiry), format: date, align: "left", colour: "none" },
    { key: "pct", label: "Move %", field: (r) => val(r.move_pct), format: iv },
    { key: "abs", label: "Move $", field: (r) => val(r.move_abs), format: (v) => v },
  ];
  return (
    <Panel title="Expected Move ▾" state={s} flex="2 1 380px">
      {s.kind === "default" && data && <DataTable columns={cols} rows={data.rows} caption="Expected move per expiry" />}
    </Panel>
  );
}

const pairs = (rows: string[][]): [string, string][] => rows.flatMap((r): [string, string][] => (r[0] !== undefined && r[1] !== undefined ? [[r[0], r[1]]] : []));

export function skewSeries(data: SkewResponse): LineSeries[] {
  return [
    { name: "25D RR", colourToken: "chart.s1", points: pairs(data.series.rr25 ?? []) },
    { name: "25D BF", colourToken: "chart.s3", style: "dashed", points: pairs(data.series.bf25 ?? []) },
  ];
}

export function SkewHistoryPanel({ state, data }: { state: PanelState; data: SkewResponse | undefined }) {
  const s = responseState(data, state);
  const series = data ? skewSeries(data) : [];
  const has = series.some((x) => x.points.length > 0);
  return (
    <Panel title="Skew History · 25D RR and BF · Lookback 1Y ▾" state={s} flex="3 1 560px" chart>
      {s.kind === "default" && data && <LineChart ariaLabel="25 delta risk reversal and butterfly history" height={300} series={series} xType="time" yFormat={iv} state={has ? { kind: "default" } : { kind: "empty", message: "No skew history stored yet" }} />}
    </Panel>
  );
}

type NowRow = SkewResponse["now"][number];

export function SkewNowPanel({ state, data }: { state: PanelState; data: SkewResponse | undefined }) {
  const s = responseState(data, state);
  const cols: Column<NowRow>[] = [
    { key: "tenor", label: "Tenor", field: (r) => text(r.tenor), format: (v) => v, align: "left", colour: "none" },
    { key: "rr25", label: "25D RR", field: (r) => val(r.rr25), format: ivSigned, colour: "sign" },
    { key: "bf25", label: "25D BF", field: (r) => val(r.bf25), format: ivSigned, colour: "sign" },
    { key: "rr10", label: "10D RR", field: (r) => val(r.rr10), format: ivSigned, colour: "sign" },
  ];
  return (
    <Panel title="Skew Now ▾" state={s} flex="2 1 380px">
      {s.kind === "default" && data && <DataTable columns={cols} rows={data.now} caption="Skew by tenor" />}
    </Panel>
  );
}
