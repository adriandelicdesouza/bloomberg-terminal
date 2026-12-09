// VAL "Inputs" panel: history CAGR and own-history bins for the filing inputs (spec 12, slice 4a).
// Read-only. The API returns percent units and bin edges; the browser only lays them out.
import type { CSSProperties } from "react";

import type { Val } from "../../../api/val";
import { Panel } from "../../../design";
import { cssVar } from "../../../theme/tokens";
import { panelState } from "../common";

export interface CagrWindow {
  years: number;
  cagr_pct: string | null;
  base_year: string | null;
  status: string;
  reason: string | null;
}
export interface CagrBody {
  as_of?: string | null;
  key: string;
  windows: CagrWindow[];
  default_years: number;
}
export interface DistBody {
  as_of?: string | null;
  key: string;
  bins: { lo: string; hi: string; count: number }[];
  n: number;
  scope: string;
  percentile: string | null;
}

/** The filing-derived inputs shown in this panel, in display order. */
export const PANEL_INPUTS: readonly [string, string][] = [
  ["revenue", "Revenue"],
  ["ebit", "Operating income"],
  ["capex", "Capex"],
  ["da", "D&A"],
  ["tax", "Tax expense"],
];

const cell: CSSProperties = { padding: "2px 8px", textAlign: "right", whiteSpace: "nowrap" };
const label: CSSProperties = { ...cell, textAlign: "left", color: cssVar("text.label") };

function windowText(w: CagrWindow | undefined): string {
  if (!w) return "n/a";
  if (w.status !== "ok" || w.cagr_pct === null) return "n/a";
  return `${w.cagr_pct}%`;
}

function Bins({ dist }: { dist: Val<DistBody> | undefined }) {
  if (dist === undefined) return <span style={{ color: cssVar("text.muted") }}>loading</span>;
  if (dist.status !== "ok" && dist.status !== "stale") {
    return <span style={{ color: cssVar("text.muted") }}>{dist.reason}</span>;
  }
  const max = Math.max(1, ...dist.value.bins.map((b) => b.count));
  return (
    <span style={{ display: "inline-flex", gap: "2px", alignItems: "flex-end", height: "14px" }}>
      {dist.value.bins.map((b, i) => (
        <span
          key={i}
          title={`${b.lo} to ${b.hi}: ${b.count} years`}
          style={{ display: "inline-block", width: "8px", height: `${(b.count / max) * 14}px`, background: cssVar("text.label") }}
        />
      ))}
    </span>
  );
}

export interface InputRowData {
  key: string;
  name: string;
  cagr?: Val<CagrBody>;
  dist?: Val<DistBody>;
}

function InputRow({ row }: { row: InputRowData }) {
  const cagr = row.cagr;
  const body = cagr && (cagr.status === "ok" || cagr.status === "stale") ? cagr.value : undefined;
  const w = (years: number) => body?.windows.find((x) => x.years === years);
  return (
    <tr>
      <td style={label}>{row.name}</td>
      <td style={cell} className="num">{windowText(w(3))}</td>
      <td style={cell} className="num">{windowText(w(5))}</td>
      <td style={cell} className="num">{windowText(w(10))}</td>
      <td style={cell}>
        <Bins dist={row.dist} />
      </td>
    </tr>
  );
}

/** Presentational: the container fetches each input and passes the states in. */
export function InputsPanel({ rows }: { rows: InputRowData[] }) {
  const first = rows[0]?.cagr;
  return (
    <Panel title="Inputs · CAGR and own history ▾" menu={[]} state={panelState(first)}>
      <table style={{ borderCollapse: "collapse", width: "100%", fontSize: "13px" }}>
        <thead>
          <tr>
            <th style={label}>Input</th>
            <th style={cell}>3Y</th>
            <th style={cell}>5Y</th>
            <th style={cell}>10Y</th>
            <th style={{ ...cell, textAlign: "left" }}>Own history</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <InputRow key={r.key} row={r} />
          ))}
        </tbody>
      </table>
    </Panel>
  );
}
