// SAMPLE DATA for the M3 page tests (ECO, VOLS, GEO, JOBS). Never rendered outside tests.
import type { Val } from "../api/val";
import type { IndicatorRow } from "../pages/eco/EcoPage";
import type { RichCheapRow } from "../pages/vols/VolsPage";
import type { DqRow, JobRow, ProviderRow } from "../pages/jobs/JobsPage";

export const SAMPLE_LABEL = "SAMPLE DATA";
const src = SAMPLE_LABEL;

export const okV = (value: string): Val<string> => ({ status: "ok", value, source: src, as_of: "2026-12-05" });
export const unavailableV = (reason = "provider down"): Val<string> => ({ status: "unavailable", reason });
export const warmingV = (reason = "IV rank needs 1Y of history; 37 days stored"): Val<string> => ({ status: "warming_up", reason });

export const ecoRows: IndicatorRow[] = [
  {
    series_id: "CPIAUCSL",
    title: "CPI all items",
    format: "pct",
    last: okV("3.1"),
    prev: okV("3.0"),
    chg: okV("0.1"),
    period: "2026-10",
    released_at: "2026-11-13",
    frequency: "M",
    source: "FRED",
    spark: [
      ["2026-07", "2.9"],
      ["2026-08", "3.0"],
      ["2026-09", "3.0"],
      ["2026-10", "3.1"],
    ],
  },
  {
    series_id: "PCEPILFE",
    title: "Core PCE price index",
    format: "pct",
    last: unavailableV("source down"),
    prev: okV("2.8"),
    chg: unavailableV("source down"),
    period: "2026-10",
    released_at: "2026-11-26",
    frequency: "M",
    source: "FRED",
    spark: [],
  },
];

export const richCheapRows: RichCheapRow[] = [
  {
    symbol: "SHOP",
    last: okV("100.10"),
    iv30: okV("0.583"),
    ivr: okV("82"),
    ivp: okV("88"),
    rich_cheap: okV("Rich"),
    term_30_90: okV("3.2"),
    skew_25d: okV("0.6"),
    hv20: okV("0.440"),
    iv_hv: okV("1.33"),
    exp_move_1m: okV("0.168"),
    as_of: "2026-12-05",
  },
  {
    symbol: "NEW",
    last: okV("20.00"),
    iv30: okV("0.300"),
    ivr: warmingV(),
    ivp: warmingV(),
    rich_cheap: okV("Cheap"),
    term_30_90: okV("-1.0"),
    skew_25d: okV("-0.4"),
    hv20: okV("0.280"),
    iv_hv: okV("1.07"),
    exp_move_1m: okV("0.087"),
    as_of: "2026-12-05",
  },
];

export const jobRows: JobRow[] = [
  { name: "prices_fx_close", label: "Prices and FX close", schedule: "Daily 17:30", enabled: true, last_run_at: "2026-12-05 17:30", last_result: "OK", next_run_at: "2026-12-08 17:30" },
  { name: "ai_digest", label: "AI digest (Haiku)", schedule: "Daily 07:00", enabled: true, last_run_at: null, last_result: "DISABLED", next_run_at: null },
];

export const providerRows: ProviderRow[] = [
  { provider: "fred", status: "ok", last_ok_at: "2026-12-06 17:31", terms_checked: "2026-11-01", rate_limit: "120/min" },
  { provider: "kalshi", status: "disabled: terms", last_ok_at: null, terms_checked: null, rate_limit: "n/a" },
];

export const dqRows: DqRow[] = [{ flag: "stale", count: 3, oldest: "2026-12-02", example_link: "/AAPL/SURF" }];
