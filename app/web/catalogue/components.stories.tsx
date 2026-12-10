// One story per component state (components.md). All values are SAMPLE DATA fixtures from src/fixtures/sample.ts.
import { DataTable, EmptyState, FormField, KeyHints, Panel, Selector, Toggle, UnavailableState, ValueCell, Banner, Toast } from "../src/design";
import type { Column } from "../src/design";
import { holdings, ok, stale, unavailable, warming, type HoldingRow } from "../src/fixtures/sample";

const identity = (s: string) => s;

const columns: Column<HoldingRow>[] = [
  { key: "ticker", label: "Ticker", field: (r) => r.ticker, format: identity },
  { key: "qty", label: "Qty", field: (r) => r.qty, format: identity, align: "right" },
  { key: "pnl", label: "P&L", field: (r) => r.pnl, format: identity, align: "right", colour: "sign", sortable: true, sortAs: "decimal" },
];

export default { title: "Design / Components" };

export const ValueCellDefault = () => <ValueCell value={ok("1234.50")} format={identity} />;
export const ValueCellSignedArrow = () => <ValueCell value={ok("-210.25")} format={identity} arrow colour="sign" />;
export const ValueCellStale = () => <ValueCell value={stale("101.10")} format={identity} />;
export const ValueCellUnavailable = () => <ValueCell value={unavailable("no mark")} format={identity} />;
export const ValueCellWarmingUp = () => <ValueCell value={warming()} format={identity} />;

export const PanelDefault = () => (
  <Panel title="Holdings">
    <DataTable columns={columns} rows={holdings} caption="Holdings (SAMPLE DATA)" />
  </Panel>
);
export const PanelLoading = () => (
  <Panel title="Holdings" state={{ kind: "loading" }}>
    <DataTable columns={columns} rows={[]} caption="Holdings (SAMPLE DATA)" />
  </Panel>
);
export const PanelUnavailable = () => (
  <Panel title="Holdings" state={{ kind: "unavailable", reason: "provider down", source: "SAMPLE DATA", asOf: "2026-12-05" }}>
    <UnavailableState reason="provider down" source="SAMPLE DATA" asOf="2026-12-05" />
  </Panel>
);
export const PanelWarmingUp = () => (
  <Panel title="IV rank" state={{ kind: "warming_up", reason: "IV rank needs 1Y of history; 37 days stored" }}>
    <UnavailableState reason="IV rank needs 1Y of history; 37 days stored" variant="warming_up" />
  </Panel>
);
export const PanelError = () => (
  <Panel title="Holdings" state={{ kind: "error", status: 500, retryInS: 5 }}>
    <EmptyState message="Request failed: 500. Retrying in 5s." />
  </Panel>
);
export const PanelEmpty = () => (
  <Panel title="Watchlist" state={{ kind: "empty", message: "Watchlist is empty · type WL ADD <TICKER>" }}>
    <EmptyState message="Watchlist is empty · type WL ADD <TICKER>" />
  </Panel>
);

export const DataTableStale = () => (
  <DataTable
    columns={columns}
    rows={[{ ticker: stale("AAPL"), qty: ok("100"), pnl: stale("1234.50") }]}
    caption="Stale row (SAMPLE DATA)"
  />
);
export const DataTableEmpty = () => (
  <DataTable columns={columns} rows={[]} caption="Empty table (SAMPLE DATA)" emptyMessage="No positions" />
);

export const KeyHintsDefault = () => (
  <KeyHints hints={[{ key: "F1", text: "Help", command: "HELP" }, { key: "F2", text: "Settings", command: "SET" }]} />
);
export const ToggleOn = () => <Toggle label="Show data" on command="SHOW" />;
export const ToggleOff = () => <Toggle label="Show data" on={false} command="SHOW" />;
export const SelectorAmber = () => (
  <Selector label="Moneyness" options={[{ value: "atm", label: "ATM" }, { value: "delta", label: "Delta" }]} value="atm" command={(v) => `AXIS ${v}`} variant="amber" />
);
export const FormFieldDecimal = () => (
  <FormField n={2} label="Quantity" name="qty" type="decimal" value="100" onChange={() => undefined} hint="SAMPLE DATA" />
);
export const FormFieldError = () => (
  <FormField n={2} label="Quantity" name="qty" type="decimal" value="0" onChange={() => undefined} error="qty must be > 0" required />
);
export const BannerInfo = () => <Banner text="Notifications paused (development)" />;
export const BannerProblem = () => <Banner text="GIS unavailable" kind="problem" />;
export const ToastInfo = () => <Toast text="Trade 1042 booked (SAMPLE DATA)" />;
export const ToastError = () => <Toast text="Trade rejected: qty must be > 0" kind="error" />;

// Added with #211 follow-up: remaining design-level states (components.md).
import { NumberedRow, StaleBadge } from "../src/design";

export const NumberedRowDefault = () => (
  <table>
    <tbody>
      <NumberedRow n={3} label="Holdings (SAMPLE DATA)" href="/?cmd=PORT" />
    </tbody>
  </table>
);
export const NumberedRowNoLink = () => (
  <table>
    <tbody>
      <NumberedRow n={12} label="No link (SAMPLE DATA)" />
    </tbody>
  </table>
);
export const StaleBadgeDefault = () => <StaleBadge reason="last close 2026-12-05 (SAMPLE DATA)" />;
export const UnavailableNotFree = () => (
  <UnavailableState reason="Options flow is not available free" source="SAMPLE DATA" variant="not_free" />
);
export const UnavailableNonUsFiler = () => (
  <UnavailableState reason="Non-US filer: no 10-K or 10-Q" source="SAMPLE DATA" variant="non_us_filer" />
);
