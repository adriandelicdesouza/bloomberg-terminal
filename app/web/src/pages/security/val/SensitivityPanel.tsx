// VAL sensitivity: fair value per share over WACC x terminal growth. Every cell is computed by the
// API (one engine run per cell). The browser only formats and takes the min and max of the
// values the API returned. docs/design/valuation-ux.md.
import type { Val } from "../../../api/val";
import { Panel } from "../../../design";
import { VisuallyHidden } from "../../../design/states";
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

/** Whether a grid cell is the base case. Compared as formatted text, so "8" and "8.00" match. */
export function isBaseCell(body: SensitivityBody, wacc: string, growth: string): boolean {
  return pct(wacc, "yield") === pct(body.base_wacc, "yield") && pct(growth, "yield") === pct(body.base_terminal_growth, "yield");
}

/** Text for a refused or missing cell, read by screen readers and shown on hover. */
export function cellReason(cell: Val<string>): string {
  return cell.status === "ok" || cell.status === "stale" ? "" : cell.reason;
}

const cellStyle = { padding: "2px 6px", textAlign: "right" as const, whiteSpace: "nowrap" as const };

export function SensitivityView({ sens }: { sens?: Val<SensitivityBody> }) {
  const body = sens && (sens.status === "ok" || sens.status === "stale") ? sens.value : undefined;
  const source = sens && (sens.status === "ok" || sens.status === "stale") ? sens.source : undefined;
  return (
    <Panel title="Sensitivity · WACC x terminal growth" state={panelState(sens)}>
      {body ? (
        <div style={{ margin: "4px 8px" }}>
          <table className="num" style={{ width: "100%", borderCollapse: "collapse", tableLayout: "fixed", fontSize: "11px" }}>
            <caption style={{ textAlign: "left", color: cssVar("text.secondary") }}>
              Fair value per share, rows WACC, columns terminal growth. Source {source} · as of {body.as_of ?? "n/a"}. Base case is bold and outlined.
            </caption>
            <thead>
              <tr>
                <th scope="col" style={cellStyle}>
                  WACC \ g
                </th>
                {body.terminal_growth.map((g) => (
                  <th key={g} scope="col" style={cellStyle}>
                    {pct(g, "yield")}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {body.wacc.map((w, i) => (
                <tr key={w}>
                  <th scope="row" style={cellStyle}>
                    {pct(w, "yield")}
                  </th>
                  {(body.cells[i] ?? []).map((cell, j) => {
                    const g = body.terminal_growth[j] ?? "";
                    const isBase = isBaseCell(body, w, g);
                    const reason = cellReason(cell);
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
                        {reason && <VisuallyHidden>{`: ${reason}`}</VisuallyHidden>}
                        {isBase && <VisuallyHidden> (base case)</VisuallyHidden>}
                      </td>
                    );
                  })}
                </tr>
              ))}
            </tbody>
          </table>
          {body.cells.some((row) => row.some((c) => c.status !== "ok")) && (
            <p style={{ color: cssVar("text.muted"), margin: "4px 0 0" }}>n/a: no value for that cell. Hover a cell or use a screen reader for the reason.</p>
          )}
        </div>
      ) : (
        <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>{valText(sens, () => "")}</p>
      )}
    </Panel>
  );
}
