// Volatility Rich / Cheap (SEC-SURF.md, Bottom row). Reused by VOLS (#132) with another universe.
import { useState } from "react";

import { DataTable, Panel, type Column, type PanelState, type Sort } from "../../../design";
import { count, pct, pts, ratio } from "../../../format";
import type { RichCheapRow } from "../shared/types";
import { fromWire } from "../../../api/val";
import { text } from "../shared/state";
import type { Command } from "../../../codes/route";

export function richCheapColumns(): Column<RichCheapRow>[] {
  return [
    { key: "ticker", label: "Symbol", field: (r) => text(r.symbol), format: (s) => s, align: "left", colour: "none", sortable: true, sortAs: "text", command: (r) => `${r.symbol} SURF` },
    { key: "iv30", label: "IV30", field: (r) => fromWire(r.iv30), format: (s) => pct(s, "iv"), sortable: true },
    { key: "iv_rank", label: "IVR", field: (r) => fromWire(r.ivr), format: count, sortable: true },
    { key: "iv_pctl", label: "IVP", field: (r) => fromWire(r.ivp), format: count, sortable: true },
    { key: "verdict", label: "Rich/Cheap", field: (r) => fromWire(r.rich_cheap), format: (s) => s, colour: "flag", flagColours: { Rich: "text.down", Cheap: "text.up", Fair: "text.value" }, sortable: true, sortAs: "text" },
    { key: "term_30_90", label: "30-90", field: (r) => fromWire(r.term_30_90), format: pts, sortable: true },
    { key: "skew_25d", label: "25D Skew", field: (r) => fromWire(r.skew_25d), format: pts, sortable: true },
    { key: "hv20", label: "HV20", field: (r) => fromWire(r.hv20), format: (s) => pct(s, "iv"), sortable: true },
    { key: "iv_hv", label: "IV/HV", field: (r) => fromWire(r.iv_hv), format: (s) => ratio(s), sortable: true },
  ];
}

/** Typed commands for rows 61-69 (the same `<T> SURF` string a click dispatches). */
export function richCheapRowCommands(rows: RichCheapRow[], numberStart = 61): Record<number, Command> {
  const out: Record<number, Command> = {};
  rows.slice(0, 9).forEach((r, i) => {
    out[numberStart + i] = { kind: "lookup", ticker: r.symbol, func: "SURF", label: r.symbol };
  });
  return out;
}

/** Rows and table for a universe. The caller owns the request; this view only shows its state. */
export function RichCheapPanel({ state, rows, universe = "Universe Holdings + Watchlist", numberStart = 61 }: { state: PanelState; rows: RichCheapRow[]; universe?: string; numberStart?: number }) {
  const [sort, setSort] = useState<Sort | undefined>(undefined);
  const columns = richCheapColumns();
  return (
    <Panel title={`Volatility Rich / Cheap · ${universe} ▾`} state={state} flex="3 1 560px">
      {state.kind === "default" && (
        <DataTable columns={columns} rows={rows} caption="Volatility rich and cheap" rowNumberStart={numberStart} sort={sort} onSort={setSort} emptyMessage="No rows in this universe" />
      )}
    </Panel>
  );
}
