// Cross-expiry price disparity scanner panel for OPT (#677).
// Every value is a Val from the API. The browser formats and sorts; it computes nothing.
import { useState } from "react";

import { fromWire, type WireVal } from "../../../api/val";
import type { RouteCtx } from "../../../codes/route";
import { DataTable, Panel, type Column, type PanelState, type Sort } from "../../../design";
import { signOf } from "../../../design/ValueCell";
import { pctChg, price, ratio } from "../../../format";
import { text } from "../shared/state";
import { suggestedSide, trdRoute, wireStr } from "./tradeLink";

export interface DisparityRow {
  contract_id: number | string;
  symbol: string;
  occ_symbol: string;
  label: string;
  expiry: string;
  bid: WireVal;
  ask: WireVal;
  mid: WireVal;
  model: WireVal;
  gap: WireVal;
  gap_pct: WireVal;
  edge_over_spread: WireVal;
  signal: WireVal;
  actionable: boolean;
}

export interface DisparitiesResponse {
  status: string;
  reason?: string | null;
  rows: DisparityRow[];
  as_of?: string | null;
}

const signed = (fmt: (s: string) => string) => (s: string) => (signOf(s) > 0 ? `+${fmt(s)}` : fmt(s));

export function disparityColumns(
  onSelect?: (contractId: string) => void,
  onTrade?: (route: RouteCtx) => void,
): Column<DisparityRow>[] {
  const detail: Column<DisparityRow>[] = onSelect
    ? [
        {
          key: "detail",
          label: "Detail",
          field: (r) => text(String(r.contract_id)),
          format: (s) => s,
          colour: "none",
          sortable: false,
          render: (r) => (
            <button type="button" aria-label={`Open contract ${r.label}`} onClick={() => onSelect(String(r.contract_id))}>
              DES
            </button>
          ),
        },
      ]
    : [];

  const trade: Column<DisparityRow>[] = onTrade
    ? [
        {
          key: "trade",
          label: "Trade",
          field: (r) => text(r.occ_symbol),
          format: (s) => s,
          colour: "none",
          sortable: false,
          render: (r) => {
            const sig = wireStr(r.signal);
            const gap = wireStr(r.gap);
            const mid = wireStr(r.mid);
            const model = wireStr(r.model);
            const side = suggestedSide({ signal: sig, gap, mid, model });
            return (
              <button type="button" aria-label={`Trade ${r.label}`} onClick={() => onTrade(trdRoute({ instrument: r.occ_symbol, side, price: mid }))}>
                TRD
              </button>
            );
          },
        },
      ]
    : [];

  return [
    { key: "label", label: "Contract", field: (r) => text(r.label), format: (s) => s, align: "left", colour: "none", sortable: true, sortAs: "text" },
    {
      key: "signal",
      label: "Signal",
      field: (r) => fromWire(r.signal),
      format: (s) => s,
      align: "left",
      colour: "flag",
      flagColours: { CHEAP: "text.up", RICH: "text.down" },
      sortable: true,
      sortAs: "text",
    },
    {
      key: "actionable",
      label: "Spread",
      field: (r) => text(r.actionable ? "CLEAR" : "WIDE"),
      format: (s) => s,
      align: "left",
      colour: "flag",
      flagColours: { CLEAR: "text.up", WIDE: "text.muted" },
      sortable: true,
      sortAs: "text",
    },
    { key: "bid", label: "Bid", field: (r) => fromWire(r.bid), format: price, sortable: true },
    { key: "ask", label: "Ask", field: (r) => fromWire(r.ask), format: price, sortable: true },
    { key: "mid", label: "Mid", field: (r) => fromWire(r.mid), format: price, sortable: true },
    { key: "model", label: "Model", field: (r) => fromWire(r.model), format: price, sortable: true },
    { key: "gap", label: "Gap", field: (r) => fromWire(r.gap), format: signed(price), colour: "sign", sortable: true, sortAs: "decimal" },
    { key: "gap_pct", label: "Gap %", field: (r) => fromWire(r.gap_pct), format: pctChg, colour: "sign", sortable: true, sortAs: "decimal" },
    { key: "edge_over_spread", label: "Edge/HS", field: (r) => fromWire(r.edge_over_spread), format: (s) => ratio(s, true), sortable: true, sortAs: "decimal" },
    ...detail,
    ...trade,
  ];
}

export function DisparitiesPanel({
  state,
  sec,
  rows,
  onSelect,
  onTrade,
}: {
  state: PanelState;
  sec: string;
  rows: DisparityRow[];
  onSelect?: (contractId: string) => void;
  onTrade?: (route: RouteCtx) => void;
}) {
  const [sort, setSort] = useState<Sort | undefined>(undefined);
  const columns = disparityColumns(onSelect, onTrade);
  return (
    <Panel title={`Disparity Scanner · ${sec} ▾`} state={state} flex="1 1 100%">
      {state.kind === "default" && (
        <DataTable
          columns={columns}
          rows={rows}
          caption="Cross-expiry price disparities"
          sort={sort}
          onSort={setSort}
          emptyMessage={`No disparities found for ${sec}`}
        />
      )}
    </Panel>
  );
}
