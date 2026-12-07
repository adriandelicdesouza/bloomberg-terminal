// Volatility Rich / Cheap (SEC-SURF.md, Bottom row). Reused by VOLS (#132) with another universe.
import { useState } from "react";

import { DataTable, Panel, type Column, type PanelState, type Sort } from "../../../design";
import { count, pct, pts, ratio } from "../../../format";
import type { RichCheapRow } from "../shared/types";

export function richCheapColumns(): Column<RichCheapRow>[] {
  return [
    { key: "ticker", label: "Symbol", field: (r) => r.ticker, format: (s) => s, align: "left", colour: "none", sortable: true, sortAs: "text", link: (r) => (r.ticker.status === "ok" ? `/${encodeURIComponent(`${r.ticker.value} US`)}/SURF` : "") },
    { key: "iv30", label: "IV30", field: (r) => r.iv30, format: (s) => pct(s, "iv"), sortable: true },
    { key: "iv_rank", label: "IVR", field: (r) => r.iv_rank, format: count, sortable: true },
    { key: "iv_pctl", label: "IVP", field: (r) => r.iv_pctl, format: count, sortable: true },
    { key: "verdict", label: "Rich/Cheap", field: (r) => r.verdict, format: (s) => s, colour: "flag", flagColours: { Rich: "text.down", Cheap: "text.up", Fair: "text.value" }, sortable: true, sortAs: "text" },
    { key: "term_30_90", label: "30-90", field: (r) => r.term_30_90, format: pts, sortable: true },
    { key: "skew_25d", label: "25D Skew", field: (r) => r.skew_25d, format: pts, sortable: true },
    { key: "hv20", label: "HV20", field: (r) => r.hv20, format: (s) => pct(s, "iv"), sortable: true },
    { key: "iv_hv", label: "IV/HV", field: (r) => r.iv_hv, format: (s) => ratio(s), sortable: true },
  ];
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
