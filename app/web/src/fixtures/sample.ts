// SAMPLE DATA: fixtures for component tests and the catalogue. Never shown as real data.
import type { Val } from "../api/val";

export const SAMPLE = "SAMPLE DATA";

export const ok = (value: string): Val => ({ status: "ok", value, source: SAMPLE, as_of: "2026-12-05" });
export const stale = (value: string): Val => ({
  status: "stale",
  value,
  source: SAMPLE,
  as_of: "2026-12-01",
  reason: "price job failed 2026-12-02",
});
export const unavailable = (reason = "provider down"): Val => ({ status: "unavailable", reason });
export const warming = (reason = "IV rank needs 1Y of history; 37 days stored"): Val => ({
  status: "warming_up",
  reason,
});

export interface HoldingRow {
  ticker: Val;
  qty: Val;
  pnl: Val;
}

export const holdings: HoldingRow[] = [
  { ticker: ok("AAPL"), qty: ok("100"), pnl: ok("1234.50") },
  { ticker: ok("MSFT"), qty: ok("50"), pnl: ok("-210.25") },
  { ticker: ok("SHOP"), qty: ok("20"), pnl: unavailable("no mark") },
  { ticker: ok("TD"), qty: ok("75"), pnl: ok("0") },
];
