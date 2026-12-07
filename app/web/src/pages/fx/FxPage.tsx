// FX: FX Research (docs/spec/frontend/pages/FX.md, issue 127). Read-only: no P&L, orders or paper trading (D11).
// Candle chart is not in this PR; panel 1 says so instead of drawing sample bars.
import type { Ledger } from "../../api/schema.gen";
import type { Val } from "../../api/val";
import { date } from "../../format";
import { Panel } from "../../design";
import { cssVar } from "../../theme/tokens";
import { Cell, MarketPanel, MIN, Table, Text, useBodyLoaded, type Loaded } from "../markets/shared";

/**
 * PROPOSED row shape. schema.gen.ts types the ledger rows as Record<string, unknown> because the backend
 * route (GET /api/fx/ledger) has no row model. Replace with the generated row type when the backend adds one.
 */
export interface LedgerRow {
  run_id: Val<string>;
  stage: Val<string>;
  test_block: Val<string>;
  logloss_vs_base: Val<string>;
  brier_vs_base: Val<string>;
  status: Val<string>;
  recorded_at: Val<string>;
}
/** The ledger body from schema.gen.ts (status, reason, as_of) with the PROPOSED rows above. */
export type LedgerBody = Omit<Ledger, "rows"> & { rows: LedgerRow[] };
/**
 * PROPOSED: GET /api/fx/status is typed in schema.gen.ts as Status, whose fields are all Record<string, unknown>.
 * Replace with the generated type when the backend types each field.
 */
export interface StoreBody {
  status?: string | null;
  reason?: string | null;
  first_bar: Val<string>;
  last_bar: Val<string>;
  bars: Val<string>;
  gaps_repaired: Val<string>;
  gaps_open: Val<string>;
  last_pull: Val<string>;
  next_pull: Val<string>;
  source: Val<string>;
}

const signed = (s: string) => (s.startsWith("-") ? s : `+${s}`);

export function LedgerTable({ body }: { body: LedgerBody }) {
  if (body.rows.length === 0) return <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>No ledger rows yet</p>;
  return (
    <Table caption="Research ledger" head={["Run", "Stage", "Test Block", "LL vs Base", "Brier vs Base", "Status", "Date"]}>
      {body.rows.map((r, i) => (
        <tr key={i} data-row={11 + i}>
          <Text>
            {String(11 + i).padStart(2, "0")}) {"value" in r.run_id ? r.run_id.value : "n/a"}
          </Text>
          <Cell v={r.stage} fmt={(s) => s} />
          <Cell v={r.test_block} fmt={(s) => s} />
          <Cell v={r.logloss_vs_base} fmt={signed} />
          <Cell v={r.brier_vs_base} fmt={signed} />
          <Cell v={r.status} fmt={(s) => s} />
          <Cell v={r.recorded_at} fmt={date} />
        </tr>
      ))}
    </Table>
  );
}

export function StoreTable({ body }: { body: StoreBody }) {
  const rows: [string, Val<string>, (s: string) => string][] = [
    ["First bar", body.first_bar, (s) => s],
    ["Last bar", body.last_bar, (s) => s],
    ["Bars stored", body.bars, (s) => s],
    ["Gaps (repaired / open)", body.gaps_repaired, (s) => s],
    ["Last pull", body.last_pull, (s) => s],
    ["Next pull", body.next_pull, (s) => s],
    ["Source", body.source, (s) => s],
  ];
  return (
    <table style={{ width: "100%" }}>
      <caption className="sr-only">Data store</caption>
      <tbody>
        {rows.map(([label, v, fmt], i) => (
          <tr key={label}>
            <th scope="row" style={{ textAlign: "left", color: cssVar("text.label"), fontWeight: 400, padding: "1px 8px" }}>
              {String(41 + i).padStart(2, "0")}) {label}
            </th>
            <Cell v={v} fmt={fmt} />
          </tr>
        ))}
      </tbody>
    </table>
  );
}

export function FxView({ ledger, store }: { ledger: Loaded<LedgerBody>; store: Loaded<StoreBody> }) {
  return (
    <div style={{ display: "flex", flexWrap: "wrap", gap: "8px" }}>
      <div style={{ flex: "3 1 560px" }}>
        <Panel title="EURUSD 1H - EMA 20 / SMA 50" state={{ kind: "unavailable", reason: "Candle chart not built yet (issue 127 follow-up)" }} chart />
      </div>
      <div style={{ flex: "3 1 560px" }}>
        <MarketPanel title="Research Ledger - Walk-Forward Runs" load={ledger}>
          {(b) => <LedgerTable body={b} />}
        </MarketPanel>
      </div>
      <div style={{ flex: "2 1 320px" }}>
        <MarketPanel title="Data Store" load={store}>
          {(b) => <StoreTable body={b} />}
        </MarketPanel>
      </div>
    </div>
  );
}

export default function FxPage() {
  const ledger = useBodyLoaded<LedgerBody>("fx-ledger", "/api/fx/ledger", { staleTime: MIN });
  const store = useBodyLoaded<StoreBody>("fx-status", "/api/fx/status", { staleTime: MIN, refetchInterval: 5 * MIN });
  return (
    <>
      <p style={{ color: cssVar("text.muted"), margin: "4px 8px" }}>FX research: read only. Keys: 0 reset zoom. Rows 11-39 open run detail.</p>
      <FxView ledger={ledger} store={store} />
    </>
  );
}
