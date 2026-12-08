// SURF 3.6 Forwards, 3.7 Dividends and 3.8 Prices (SEC-SURF.md, "Main-panel tables"). Every cell is a
// Val from the API; the browser computes nothing. Fields the API does not return yet (American and
// European-equivalent prices, early-exercise premium, dividend gap) are not shown as columns; the
// panel note says so, so nothing is invented.
import { DataTable, Panel, type Column, type PanelState } from "../../../design";
import { fromWire } from "../../../api/val";
import type { Val } from "../../../api/val";
import { date, greek, pct, price } from "../../../format";
import { text } from "../shared/state";
import type { DividendsResponse, RowsResponse, PricesResponse } from "../shared/types";

type Wire = Parameters<typeof fromWire>[0];

/** A route that answers `status: unavailable` shows its reason; nothing else is made up. */
export function responseState(r: { status: "ok" | "unavailable"; reason?: string | null } | undefined, base: PanelState): PanelState {
  if (base.kind !== "default" || !r) return base;
  if (r.status === "unavailable") return { kind: "unavailable", reason: r.reason ?? "unavailable" };
  return base;
}

const label = (s: string): Val => text(s);
const val = (v: Wire): Val => fromWire(v) as Val;
const intText = (n: number): Val => text(String(n));

type FwdRow = RowsResponse["rows"][number];

export function ForwardsPanel({ state, data }: { state: PanelState; data: RowsResponse | undefined }) {
  const cols: Column<FwdRow>[] = [
    { key: "expiry", label: "Expiry", field: (r) => label(r.expiry), format: date, align: "left", sortable: true, sortAs: "text" },
    { key: "forward", label: "Forward", field: (r) => val(r.forward), format: price },
    { key: "residual", label: "Parity residual", field: (r) => val(r.parity_residual), format: (s) => greek(s, 4) },
    { key: "strikes", label: "Strikes used", field: (r) => intText(r.strikes_used), format: (s) => s },
    { key: "rate", label: "Rate", field: (r) => val(r.rate), format: (s) => pct(s, "yield") },
    { key: "div", label: "Implied div", field: (r) => val(r.implied_dividend), format: price },
    { key: "borrow", label: "Implied borrow", field: (r) => val(r.borrow), format: (s) => pct(s, "yield") },
  ];
  const s = responseState(data, state);
  return (
    <Panel title="Forwards by Expiry · Put-Call Parity ▾" state={s} flex="3 1 560px">
      {s.kind === "default" && data && <DataTable columns={cols} rows={data.rows} caption="Forwards by expiry" rowNumberStart={11} />}
    </Panel>
  );
}

export function ForwardInputsPanel({ state, data }: { state: PanelState; data: RowsResponse | undefined }) {
  const s = responseState(data, state);
  const first = data?.rows[0];
  return (
    <Panel title="Forward Inputs ▾" state={s} flex="2 1 380px">
      {s.kind === "default" && data && (
        <ul style={{ margin: "2px 8px", paddingLeft: "16px" }}>
          <li>Method: put-call parity from the stored surface fit</li>
          <li>Expiries: {data.rows.length}</li>
          <li>Rate curve date: {first?.rate_curve_date ? date(first.rate_curve_date) : "n/a"}</li>
          <li>Residual threshold: not returned by the API</li>
        </ul>
      )}
    </Panel>
  );
}

interface DivLine {
  expiry: string;
  ex_date: string;
  amount: Val;
  kind: string | null | undefined;
  source: string | null | undefined;
}

function divLines(data: DividendsResponse): DivLine[] {
  return data.rows.flatMap((r) => r.entries.map((e) => ({ expiry: r.expiry, ex_date: e.ex_date, amount: fromWire(e.amount), kind: e.kind, source: e.source })));
}

export function DividendsPanel({ state, data }: { state: PanelState; data: DividendsResponse | undefined }) {
  const cols: Column<DivLine>[] = [
    { key: "ex", label: "Ex-date", field: (r) => label(r.ex_date), format: date, align: "left", sortable: true, sortAs: "text" },
    { key: "amount", label: "Amount", field: (r) => r.amount, format: (s) => greek(s, 4) },
    { key: "kind", label: "Status", field: (r) => label(r.kind ?? "n/a"), format: (s) => s, align: "left", colour: "flag", flagColours: { projected: "text.warning" } },
    { key: "source", label: "Source", field: (r) => label(r.source ?? "n/a"), format: (s) => s, align: "left", colour: "none" },
  ];
  const s = responseState(data, state);
  const lines = data ? divLines(data) : [];
  const empty: PanelState = s.kind === "default" && lines.length === 0 ? { kind: "empty", message: "No dividends stored for this security" } : s;
  return (
    <Panel title="Dividends · Discrete Schedule vs Implied ▾" state={empty} flex="3 1 560px">
      {empty.kind === "default" && <DataTable columns={cols} rows={lines} caption="Dividend schedule" rowNumberStart={11} />}
    </Panel>
  );
}

export function DividendSourcesPanel({ state, data }: { state: PanelState; data: DividendsResponse | undefined }) {
  const cols: Column<DividendsResponse["rows"][number]>[] = [
    { key: "expiry", label: "To expiry", field: (r) => label(r.expiry), format: date, align: "left" },
    { key: "n", label: "Dividends", field: (r) => intText(r.entries.length), format: (s) => s },
    { key: "implied", label: "Implied yield", field: (r) => val(r.implied_yield), format: (s) => pct(s, "yield") },
  ];
  const s = responseState(data, state);
  return (
    <Panel title="Dividend Sources ▾" state={s} flex="2 1 380px">
      {s.kind === "default" && data && <DataTable columns={cols} rows={data.rows} caption="Dividends to each expiry, with the yield implied by forwards" />}
    </Panel>
  );
}

type PriceRow = PricesResponse["rows"][number];

export function PricesPanel({ state, data, expiry }: { state: PanelState; data: PricesResponse | undefined; expiry: string }) {
  const cols: Column<PriceRow>[] = [
    { key: "label", label: "Contract", field: (r) => label(r.label), format: (s) => s, align: "left", sortable: true, sortAs: "text" },
    { key: "bid", label: "Bid", field: (r) => val(r.bid), format: price },
    { key: "ask", label: "Ask", field: (r) => val(r.ask), format: price },
    { key: "mid", label: "Mid", field: (r) => val(r.mid), format: price },
    { key: "last", label: "Last", field: (r) => val(r.last), format: price },
    { key: "oi", label: "Open int", field: (r) => val(r.open_interest), format: (s) => s },
    { key: "quote", label: "Quote", field: (r) => val(r.quote_status), format: (s) => s, align: "left", colour: "none" },
  ];
  const s = responseState(data, state);
  return (
    <Panel title={`Contract Prices · ${expiry ? date(expiry) : "no expiry"} ▾`} state={s} flex="3 1 560px">
      {s.kind === "default" && data && <DataTable columns={cols} rows={data.rows} caption="Contract prices" rowNumberStart={11} />}
    </Panel>
  );
}

export function EarlyExercisePanel() {
  return (
    <Panel title="Early-Exercise Premium ▾" state={{ kind: "unavailable", reason: "American, European-equivalent and early-exercise premium are not stored yet (de-Americanisation, issue 107)" }} flex="2 1 380px">
      {null}
    </Panel>
  );
}
