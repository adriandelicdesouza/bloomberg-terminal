// VOLS: Vol Screener (docs/spec/frontend/pages/VOLS.md). Rich/cheap rows across the universe.
// Response types come from schema.gen.ts (GET /api/surface/richcheap).
import { useState } from "react";

import type { RichCheapResponse as WireRichCheapResponse, RichCheapRow as WireRichCheapRow } from "../../api/schema.gen";
import { fromWire, type Val } from "../../api/val";
import { DataTable, EmptyState, KeyHints, Panel, type Column, type Sort } from "../../design";
import type { PageProps } from "../../codes/registry";
import { date, pct, pctChg, price, ratio } from "../../format";
import { cssVar } from "../../theme/tokens";
import { loadedState, text, useLoaded } from "../shared/apiData";

/** The page's row model: every metric is a Val, converted from the generated wire row by toVolRow. */
type VolVals = "last" | "iv30" | "ivr" | "ivp" | "rich_cheap" | "term_30_90" | "skew_25d" | "hv20" | "iv_hv" | "exp_move_1m";
export type RichCheapRow = { symbol: string; as_of: string } & Record<VolVals, Val<string>>;

function toVolRow(r: WireRichCheapRow): RichCheapRow {
  return {
    symbol: r.symbol,
    as_of: r.as_of ?? "",
    last: fromWire(r.last),
    iv30: fromWire(r.iv30),
    ivr: fromWire(r.ivr),
    ivp: fromWire(r.ivp),
    rich_cheap: fromWire(r.rich_cheap),
    term_30_90: fromWire(r.term_30_90),
    skew_25d: fromWire(r.skew_25d),
    hv20: fromWire(r.hv20),
    iv_hv: fromWire(r.iv_hv),
    exp_move_1m: fromWire(r.exp_move_1m),
  };
}

export type Filter = "all" | "rich" | "cheap";

const TEN_MIN = 10 * 60 * 1000;

function mapVal(v: Val<string>, f: (s: string) => string): Val<string> {
  return v.status === "ok" || v.status === "stale" ? { ...v, value: f(v.value) } : v;
}

const COLUMNS: Column<RichCheapRow>[] = [
  { key: "symbol", label: "Symbol", field: (r) => text(r.symbol), format: (s) => s, align: "left", link: (r) => `${r.symbol} SURF` },
  { key: "last", label: "Last", field: (r) => mapVal(r.last, price), format: (s) => s, align: "right" },
  { key: "iv30", label: "IV30", field: (r) => mapVal(r.iv30, pct), format: (s) => s, align: "right", sortable: true },
  { key: "ivr", label: "IVR", field: (r) => mapVal(r.ivr, pct), format: (s) => s, align: "right", sortable: true },
  { key: "ivp", label: "IVP", field: (r) => mapVal(r.ivp, pct), format: (s) => s, align: "right", sortable: true },
  { key: "rich_cheap", label: "Rich/Cheap", field: (r) => r.rich_cheap, format: (s) => s, align: "left", colour: "flag", flagColours: { Rich: "text.down", Cheap: "text.up" }, sortable: true, sortAs: "text" },
  { key: "term", label: "30-90", field: (r) => mapVal(r.term_30_90, pctChg), format: (s) => s, align: "right", colour: "sign", sortable: true },
  { key: "skew", label: "25D Skew", field: (r) => mapVal(r.skew_25d, pctChg), format: (s) => s, align: "right", colour: "sign", sortable: true },
  { key: "hv20", label: "HV20", field: (r) => mapVal(r.hv20, pct), format: (s) => s, align: "right", sortable: true },
  { key: "iv_hv", label: "IV/HV", field: (r) => mapVal(r.iv_hv, ratio), format: (s) => s, align: "right", sortable: true },
  { key: "exp", label: "Exp Move 1M", field: (r) => mapVal(r.exp_move_1m, pct), format: (s) => s, align: "right", sortable: true },
  { key: "as_of", label: "As of", field: (r) => text(date(r.as_of)), format: (s) => s, align: "right", sortable: true, sortAs: "text" },
];

/** Filter a list the API already returned. Rich/Cheap are the API's own words, not a computed flag. */
export function filterRows(rows: RichCheapRow[], filter: Filter): RichCheapRow[] {
  if (filter === "all") return rows;
  const word = filter === "rich" ? "Rich" : "Cheap";
  return rows.filter((r) => (r.rich_cheap.status === "ok" || r.rich_cheap.status === "stale") && r.rich_cheap.value === word);
}

export function VolsView({ rows, asOf, filter, universe }: { rows: RichCheapRow[]; asOf: string; filter: Filter; universe: string }) {
  const [sort, setSort] = useState<Sort>({ key: "ivr", dir: "desc" });
  const shown = filterRows(rows, filter);
  return (
    <>
      <p style={{ margin: "4px 8px", color: cssVar("text.label") }}>
        RICH / CHEAP · UNIVERSE {rows.length} NAMES · STORED {asOf ? date(asOf) : "n/a"}
      </p>
      <Panel title={`Volatility Rich / Cheap · Universe ${universe} ▾`} menu={[{ label: "Only Rich", command: "R" }, { label: "Only Cheap", command: "H" }, { label: "All", command: "A" }]} state={{ kind: "default" }}>
        {shown.length === 0 ? (
          <EmptyState message={rows.length === 0 ? "No surfaces stored yet · first snapshot after 16:45" : `No ${filter} names in this universe`} />
        ) : (
          <DataTable columns={COLUMNS} rows={shown} caption="Volatility rich and cheap" rowNumberStart={11} sort={sort} onSort={setSort} emptyMessage="No names" />
        )}
      </Panel>
      <KeyHints
        hints={[
          { key: "R", text: "rich", command: "R" },
          { key: "H", text: "cheap", command: "H" },
          { key: "A", text: "all", command: "A" },
          { key: "SORT", text: "<COL>", command: "SORT" },
          { key: "11-93", text: "surface", command: "VOLS" },
        ]}
      />
    </>
  );
}

export function VolsPage({ route }: PageProps) {
  const query = new URLSearchParams(route.kind === "global" ? route.query : "");
  const filter: Filter = query.get("filter") === "rich" ? "rich" : query.get("filter") === "cheap" ? "cheap" : "all";
  const q = useLoaded<WireRichCheapResponse>(["vols", "richcheap"], "/api/surface/richcheap?universe=all&sort=iv_rank:desc&limit=500", TEN_MIN);
  const state = loadedState(q);
  if (state.kind !== "default") {
    return <Panel title="Volatility Rich / Cheap ▾" state={state} />;
  }
  if (q.data?.kind !== "ok") return null;
  return <VolsView rows={q.data.data.rows.map(toVolRow)} asOf={q.data.data.as_of ?? ""} filter={filter} universe="all" />;
}
