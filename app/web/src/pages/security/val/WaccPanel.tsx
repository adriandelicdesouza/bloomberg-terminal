// VAL WACC breakdown: the inputs that feed WACC, with source and as-of. Uses only the data the
// VAL page already loads (whatif/defaults inputs and latest rows). No arithmetic in the browser:
// fractions are shifted for display by the format helpers. docs/design/valuation-ux.md.
import type { Val } from "../../../api/val";
import { Panel, DataTable, type Column } from "../../../design";
import { fractionToPercentText, ratio } from "../../../format";
import { panelState } from "../common";

export interface WaccInput {
  key: string;
  label: string;
  /** A decimal fraction for "pct" units, a plain decimal for "x" (beta). */
  value: string;
  unit: string;
}

export interface WaccBody {
  inputs: WaccInput[];
  as_of?: string | null;
}

const WACC_KEYS = ["risk_free", "beta", "erp", "credit_spread", "tax_rate", "terminal_growth"] as const;

export interface WaccRow {
  label: string;
  value: string;
  source: string;
  as_of: string;
}

/** Rows for the WACC inputs, in a fixed order, formatted for display. Missing keys are skipped. */
export function waccRows(body: WaccBody, source: string): WaccRow[] {
  const asOf = body.as_of ?? "n/a";
  return WACC_KEYS.flatMap((key) => {
    const input = body.inputs.find((i) => i.key === key);
    if (!input) return [];
    const text = input.unit === "x" ? ratio(input.value) : fractionToPercentText(input.value) + "%";
    return [{ label: input.label, value: text, source, as_of: asOf }];
  });
}

const COLUMNS: Column<WaccRow>[] = [
  { key: "input", label: "WACC input", field: (r) => ({ status: "ok", value: r.label, source: r.source, as_of: r.as_of }), format: (s) => s, align: "left" },
  { key: "value", label: "Value", field: (r) => ({ status: "ok", value: r.value, source: r.source, as_of: r.as_of }), format: (s) => s },
  { key: "source", label: "Source", field: (r) => ({ status: "ok", value: r.source, source: r.source, as_of: r.as_of }), format: (s) => s, align: "left" },
  { key: "as_of", label: "As of", field: (r) => ({ status: "ok", value: r.as_of, source: r.source, as_of: r.as_of }), format: (s) => s, align: "left" },
];

export function WaccView({ wacc }: { wacc?: Val<WaccBody> }) {
  const ok = wacc && (wacc.status === "ok" || wacc.status === "stale") ? wacc : undefined;
  const rows = ok ? waccRows(ok.value, ok.source) : [];
  return (
    <Panel title="WACC breakdown" state={panelState(wacc)}>
      <DataTable columns={COLUMNS} rows={rows} caption="WACC inputs with source and as-of" emptyMessage="No WACC inputs for this run" />
    </Panel>
  );
}
