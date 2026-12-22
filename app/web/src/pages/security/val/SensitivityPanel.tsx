// VAL sensitivity: fair value per share over WACC x terminal growth. Every cell is computed by the
// API (one engine run per cell). The browser only formats and takes the min and max of the
// values the API returned. docs/design/valuation-ux.md.
import type { Val } from "../../../api/val";
import { Panel } from "../../../design";
import { pct, price } from "../../../format";
import { cssVar } from "../../../theme/tokens";
import { panelState, valText } from "../common";

export interface SensitivityBody {
  wacc: string[];
  terminal_growth: string[];
  /** Min and max of the ok cells, computed in Python. Null when no cell is ok. */
  range_low: string | null;
  range_high: string | null;
  cells: Val<string>[][];
  base_wacc: string;
  base_terminal_growth: string;
  as_of?: string | null;
}

/** The grid's low and high fair value (computed by the API), or null when no cell is ok. */
export function sensitivityRange(body: SensitivityBody): { lo: string; hi: string } | null {
  return body.range_low !== null && body.range_high !== null ? { lo: body.range_low, hi: body.range_high } : null;
}

const cellStyle = { padding: "2px 8px", textAlign: "right" as const, whiteSpace: "nowrap" as const };

export function SensitivityView({ sens }: { sens?: Val<SensitivityBody> }) {
  const body = sens && (sens.status === "ok" || sens.status === "stale") ? sens.value : undefined;
  const source = sens && (sens.status === "ok" || sens.status === "stale") ? sens.source : undefined;
  return (
    <Panel title="Sensitivity · WACC x terminal growth" state={panelState(sens)}>
      {body ? (
        <div style={{ overflowX: "hidden", margin: "4px 8px" }}>
          <table className="num" style={{ width: "100%", borderCollapse: "collapse" }}>
            <caption style={{ textAlign: "left", color: cssVar("text.muted") }}>
              Fair value per share, rows WACC, columns terminal growth. Source {source} · as of {body.as_of ?? "n/a"}
            </caption>
            <thead>
              <tr>
                <th style={cellStyle}>WACC \ g</th>
                {body.terminal_growth.map((g) => (
                  <th key={g} style={cellStyle}>
                    {pct(g, "yield")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {body.wacc.map((w, i) => (
                <tr key={w}>
                  <th style={cellStyle}>{pct(w, "yield")}</th>
                  {(body.cells[i] ?? []).map((cell, j) => {
                    const isBase = w === body.base_wacc && body.terminal_growth[j] === body.base_terminal_growth;
                    return (
                      <td
                        key={j}
                        style={{
                          ...cellStyle,
                          fontWeight: isBase ? 700 : 400,
                          outline: isBase ? `1px solid ${cssVar("text.secondary")}` : "none",
                          color: cell.status === "ok" ? cssVar("text.secondary") : cssVar("text.muted"),
                        }}
                        title={cell.status === "ok" ? `source ${cell.source} · as of ${cell.as_of}` : cell.reason}
                      >
                        {cell.status === "ok" ? price(cell.value) : "n/a"}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>{valText(sens, () => "")}</p>
      )}
    </Panel>
  );
}
