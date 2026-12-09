// VAL: the forecast drivers the DCF base case uses, next to their history.
// Values come from the API: each driver's historical mean and spread, and the yearly path the
// base case runs. Percent values are shown as the API sends them; no figures are computed here.
import { DataTable, Panel, type Column, type PanelState } from "../../../design";
import type { Val } from "../../../api/val";
import { fractionToPercentText } from "../../../format";
import { yearsAfter } from "../../../charts/geometry";

export interface DriverSeriesVal {
  key: string;
  label: string;
  points: { year: string; value: string | null }[];
  band: { mean: string | null; sd: string | null; n: number };
}

export interface DefaultsVal {
  paths: Record<string, string[]>;
}

const LABELS: Record<string, string> = {
  growth: "Revenue growth",
  ebit_margin: "Operating margin",
  da_pct: "D&A % of revenue",
  capex_pct: "Capex % of revenue",
};

interface Row {
  key: string;
  label: string;
  mean: string;
  sd: string;
  years: string[];
}

const pctOf = (v: string | null | undefined): string => (v === null || v === undefined ? "n/a" : `${v}%`);

export function DriverPathsPanel({
  drivers,
  defaults,
  state,
}: {
  drivers?: Val<{ drivers: DriverSeriesVal[] }>;
  defaults?: Val<DefaultsVal>;
  state: PanelState;
}) {
  const body = drivers && (drivers.status === "ok" || drivers.status === "stale") ? drivers.value.drivers : undefined;
  const paths = defaults && (defaults.status === "ok" || defaults.status === "stale") ? defaults.value.paths : undefined;
  const lastYear = body?.[0]?.points.filter((p) => p.value !== null).at(-1)?.year ?? "";
  const yearLabels = Array.from({ length: 5 }, (_, i) => (lastYear ? yearsAfter(lastYear, i + 1).slice(0, 4) : `Y${i + 1}`));

  const rows: Row[] = (body ?? []).map((d) => {
    const path = paths?.[d.key] ?? [];
    return {
      key: d.key,
      label: LABELS[d.key] ?? d.label,
      mean: pctOf(d.band.mean),
      sd: pctOf(d.band.sd),
      years: yearLabels.map((_, i) => (path[i] === undefined ? "n/a" : `${fractionToPercentText(path[i] ?? "0")}%`)),
    };
  });

  const columns: Column<Row>[] = [
    { key: "label", label: "Driver", field: (r) => ({ status: "ok", value: r.label, source: "", as_of: "" }), format: (s) => s, align: "left" },
    { key: "mean", label: "History mean", field: (r) => ({ status: "ok", value: r.mean, source: "", as_of: "" }), format: (s) => s },
    { key: "sd", label: "± 1 sd", field: (r) => ({ status: "ok", value: r.sd, source: "", as_of: "" }), format: (s) => s },
    ...yearLabels.map((y, i) => ({
      key: `y${i}`,
      label: `${y} base`,
      field: (r: Row) => ({ status: "ok" as const, value: r.years[i] ?? "n/a", source: "", as_of: "" }),
      format: (s: string) => s,
    })),
  ];

  return (
    <Panel title="Forecast drivers (DCF base case) ▾" state={state}>
      {rows.length > 0 && <DataTable caption="Forecast drivers: history and base-case path" columns={columns} rows={rows} emptyMessage="No drivers" />}
    </Panel>
  );
}
