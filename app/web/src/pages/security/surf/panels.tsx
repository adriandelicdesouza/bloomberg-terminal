// SURF panels: 3.1 Vol Table, the side column (Term Structure, Implied vs Realized) and the
// not-built placeholder for sub-tabs whose bodies are blocked on owner decisions (#219-#221).
import { DataTable, Panel, type Column, type PanelState } from "../../../design";
import { Heatmap } from "../../../charts";
import { greek, ivPct, pts, ratio } from "../../../format";
import { fromWire, type Val } from "../../../api/val";
import { mapVal } from "../common";
import { naText, text, valState } from "../shared/state";
import type { IvHvResponse, SurfaceGridResponse, TermResponse, TermPoint, SmilePoint } from "../shared/types";

export const SUB_NAMES: Record<string, string> = {
  "3.2": "3D Surface",
  "3.3": "Smile",
  "3.4": "Term",
  "3.5": "Skew",
  "3.6": "Forwards",
  "3.7": "Dividends",
  "3.8": "Prices",
};

/** Sub-tabs whose bodies are not built: an honest state, not a blank or a placeholder value. */
export function NotBuilt({ sub }: { sub: string }) {
  return (
    <Panel title={`${sub}) ${SUB_NAMES[sub] ?? ""} ▾`} state={{ kind: "unavailable", reason: "Not built yet: this tab waits on an owner decision (issues 219, 220 and 221)" }}>
      {null}
    </Panel>
  );
}

export function VolTablePanel({ state, grid, axis, expMode }: { state: PanelState; grid: SurfaceGridResponse | undefined; axis: string; expMode: string }) {
  const title = `Vol Table · ${axis} x ${expMode} ▾`;
  if (state.kind !== "default" || !grid) return <Panel title={title} state={state} flex="3 1 560px">{null}</Panel>;
  return (
    <Panel title={title} state={state} flex="3 1 560px">
      <Heatmap
        ariaLabel="Implied volatility table: tenors by moneyness"
        rows={grid.rows}
        cols={grid.cols}
        cells={grid.cells.map((row) => row.map((c) => fromWire(c)))}
        legend={{ min: grid.legend.min ?? "", max: grid.legend.max ?? "" }}
        format={(s) => ivPct(s)}
        height={320}
      />
    </Panel>
  );
}

export function TermPanel({ state, term }: { state: PanelState; term: TermResponse | undefined }) {
  const termCols: Column<TermPoint>[] = [
    { key: "tenor", label: "Tenor", field: (r) => text(r.tenor), format: (s) => s, align: "left", colour: "none" },
    { key: "iv", label: "IV %", field: (r) => fromWire(r.iv), format: (s) => ivPct(s, 2) },
  ];
  const smileCols: Column<SmilePoint>[] = [
    { key: "x", label: "Smile (Moneyness) 3M", field: (r) => text(r.x_label), format: (s) => s, align: "left", colour: "none" },
    { key: "iv", label: "IV %", field: (r) => fromWire(r.iv), format: (s) => ivPct(s, 2) },
  ];
  return (
    <Panel title="Term Structure · ATM ▾" state={state} flex="2 1 380px">
      {state.kind === "default" && term && (
        <div>
          <p style={{ margin: "2px 8px" }}>
            {naText(fromWire(term.structure), (s) => s)} · 3M/30D {naText(fromWire(term.ratio_3m_30d), (s) => ratio(s))} · Spread {naText(fromWire(term.spread_pts), pts)}
          </p>
          <DataTable columns={termCols} rows={term.term} caption="Term structure ATM IV" />
          <DataTable columns={smileCols} rows={term.smile} caption="Smile at the 3M tenor" />
        </div>
      )}
    </Panel>
  );
}

/** IV and HV are fractions (shown as %), the IV30/IV90 ratio has 2 dp, rank and percentile 1 dp. */
function measureFormat(label: string): (s: string) => string {
  if (/rank|percentile/i.test(label)) return (s) => greek(s, 1);
  if (/\//.test(label)) return (s) => ratio(s);
  return (s) => ivPct(s, 2);
}

export function IvHvPanel({ state, data }: { state: PanelState; data: IvHvResponse | undefined }) {
  const cols: Column<{ label: string; value: Val }>[] = [
    { key: "label", label: "Measure", field: (r) => text(r.label), format: (s) => s, align: "left", colour: "none" },
    { key: "value", label: "Current", field: (r) => r.value, format: (s) => s },
  ];
  return (
    <Panel title="Implied vs Realized · Lookback 1Y ▾" state={state} flex="2 1 380px">
      {state.kind === "default" && data && (
        <>
          <DataTable columns={cols} rows={data.measures.map((m) => ({ label: m.label, value: mapVal(fromWire(m.value) as Val<string>, measureFormat(m.label)) }))} caption="Implied vs realized" rowNumberStart={51} />
          <p style={{ margin: "2px 8px", color: "inherit" }}>history starts at first stored snapshot</p>
        </>
      )}
    </Panel>
  );
}

/** State for a section from its request and Val status, used by the side panels. */
export function sectionState(requestDone: { isPending: boolean; isError: boolean; error: unknown }, status: Val<unknown> | null): PanelState {
  if (requestDone.isPending) return { kind: "loading" };
  if (requestDone.isError) return { kind: "unavailable", reason: "API route not available yet" };
  if (status) return valState(status) ?? { kind: "default" };
  return { kind: "default" };
}
