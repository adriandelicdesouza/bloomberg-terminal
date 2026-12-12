// Forecast income statement, cash flow and balance sheet from the engine's three-statement roll.
// Values come from POST /api/val/{id}/statements/forecast for the current yearly drivers. The
// opening balance sheet is a plug (working capital only), so balance-sheet levels are labelled.
import { useQuery } from "@tanstack/react-query";

import { apiFetch } from "../../../api/client";
import { failureState } from "../../shared/data";
import { Panel, type PanelState } from "../../../design";
import { cssVar } from "../../../theme/tokens";

interface YearStatement {
  year: string;
  income: Record<string, string>;
  cash_flow: Record<string, string>;
  balance_sheet: Record<string, string>;
  unlevered_fcff: string;
  checks_ok: boolean;
}

interface ForecastBody {
  unit: string;
  years: YearStatement[];
  fair_value: string;
}

const LINES: { section: string; key: string; label: string; table: "income" | "cash_flow" | "balance_sheet" }[] = [
  { section: "Income statement", key: "revenue", label: "Revenue", table: "income" },
  { section: "Income statement", key: "ebit", label: "EBIT", table: "income" },
  { section: "Income statement", key: "net_income", label: "Net income", table: "income" },
  { section: "Cash flow", key: "cfo", label: "Operating cash flow", table: "cash_flow" },
  { section: "Cash flow", key: "capex", label: "Capex", table: "cash_flow" },
  { section: "Cash flow", key: "net_change_in_cash", label: "Net change in cash", table: "cash_flow" },
  { section: "Balance sheet (opening is a plug)", key: "cash", label: "Cash", table: "balance_sheet" },
  { section: "Balance sheet (opening is a plug)", key: "operating_current_assets", label: "Operating current assets", table: "balance_sheet" },
  { section: "Balance sheet (opening is a plug)", key: "equity", label: "Equity", table: "balance_sheet" },
];

export function ForecastStatementsPanel({ instrumentId, paths }: { instrumentId: number; paths: Record<string, string[]> }) {
  const key = JSON.stringify(paths);
  const q = useQuery({
    queryKey: ["val", "forecast-statements", instrumentId, key],
    queryFn: async () => {
      const res = await apiFetch(`/api/val/${instrumentId}/statements/forecast`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths }),
      });
      return (await res.json()) as { status: string; value?: ForecastBody; reason?: string };
    },
    enabled: Object.keys(paths).length > 0,
  });
  const body = q.data && q.data.status === "ok" ? q.data.value : undefined;
  // A failed request keeps its own cause: a 401 or 404 is shown as such, not as a network error (#598).
  const state: PanelState = q.isError
    ? failureState(q.error)
    : q.data
      ? body
        ? { kind: "default" }
        : { kind: "unavailable", reason: q.data.reason ?? "not available", source: "erp_engine three-statement" }
      : { kind: "loading" };
  const years = body?.years ?? [];
  return (
    <Panel title="Forecast statements (USD m, three-statement roll) ▾" state={state}>
      {body && (
        <div style={{ overflowX: "hidden", padding: "4px 8px" }}>
          <p style={{ margin: "0 0 4px", color: cssVar("text.muted"), fontSize: "12px" }}>
            Checks: {years.every((y) => y.checks_ok) ? "all years balance and tie" : "a check failed"} · fair value {body.fair_value}
          </p>
          <table style={{ width: "100%", tableLayout: "fixed", borderCollapse: "collapse", fontSize: "12px" }}>
            <caption className="sr-only">Forecast statements by year</caption>
            <thead>
              <tr>
                <th style={{ textAlign: "left", fontWeight: 400, color: cssVar("text.label") }}>Line</th>
                {years.map((y) => (
                  <th key={y.year} style={{ textAlign: "right", fontWeight: 400, color: cssVar("text.label") }}>
                    {y.year}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {LINES.map((line, i) => (
                <tr key={line.key} style={{ borderTop: i === 0 || LINES[i - 1]?.section !== line.section ? `1px solid ${cssVar("text.muted")}` : undefined }}>
                  <td style={{ color: cssVar("text.value"), padding: "1px 4px" }}>{line.label}</td>
                  {years.map((y) => (
                    <td key={y.year} style={{ textAlign: "right", padding: "1px 4px", overflow: "hidden" }}>
                      {y[line.table][line.key] ?? "n/a"}
                    </td>
                  ))}
                </tr>
              ))}
              <tr>
                <td style={{ color: cssVar("text.value"), padding: "1px 4px" }}>Unlevered FCFF</td>
                {years.map((y) => (
                  <td key={y.year} style={{ textAlign: "right", padding: "1px 4px" }}>
                    {y.unlevered_fcff}
                  </td>
                ))}
              </tr>
            </tbody>
          </table>
        </div>
      )}
    </Panel>
  );
}
