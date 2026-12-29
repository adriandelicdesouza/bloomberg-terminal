// Response shapes for the security tabs. Bodies that the schema types come from schema.gen.ts. Row shapes the
// schema types as Record<string, unknown>, and routes that have no generated type (or no route at all), are
// PROPOSED here and marked as such.
// They are not in api/schema.gen.ts yet: the routes are built by #112 and #216, and
// scripts/gen_api_types.py only emits routes that exist in the backend OpenAPI schema. When the
// routes land, regenerate schema.gen.ts and import these from there instead.
import type {
  Holders as HoldersWire,
  Insiders as InsidersWire,
  Ratios as RatiosWire,
  Statements as StatementsWire,
} from "../../api/schema.gen";
import type { Val } from "../../api/val";

// VAL
export type ValFormat = "price" | "pct" | "pctChg" | "range";

export interface ValRow {
  key: string;
  label: string;
  format: ValFormat;
  prior: Val<string>;
  current: Val<string>;
  change: Val<string>;
  source: string;
  as_of: string;
}

export interface ValLatest {
  rows: ValRow[];
  run_id: string;
  prior_run_id?: string | null;
  engine_version: string;
  as_of: string;
}

export interface Belief {
  p10: Val<string>;
  p50: Val<string>;
  p90: Val<string>;
  price: Val<string>;
  fair_value: Val<string>;
  density?: [string, string][];
  draws: string;
  run_at: string;
  as_of?: string;
}

export interface AuditRow {
  key: string;
  label: string;
  value: Val<string>;
  delta_vs_engine: Val<string> | null;
  status: string;
  reason?: string;
}

export interface Audit {
  rows: AuditRow[];
  as_of: string;
}

export interface SignalRow {
  family: string;
  label: string;
  value: Val<string>;
  status: string;
  detail?: Record<string, string>;
}

export interface Signals {
  families: SignalRow[];
  verdict: SignalRow;
  as_of: string;
}

/** GET /api/ai/drafts?subject=&kind=narrative&latest=1. 404 means no draft yet. */
export interface Draft {
  text: string;
  model: string;
  created_at: string;
  approved_at?: string | null;
  check_failed?: boolean;
  as_of?: string;
}

// FA
export type Statement = "income" | "balance" | "cashflow";

/** Source filing of one side of a restatement. PROPOSED until schema.gen.ts types the dict. */
export interface RestatementFiling {
  accession: string;
  form: string;
  filed_date: string;
  url: string;
}

/** Decimal fields are strings: the browser formats them and does no arithmetic. */
export interface RestatementCell {
  prior_value: string;
  new_value: string;
  delta: string;
  pct_change: string | null;
  sign_flip: boolean;
  material: boolean;
  prior: RestatementFiling;
  new: RestatementFiling;
}

export interface RestatementItem extends RestatementCell {
  tag: string;
  unit: string;
  period_start: string | null;
  period_end: string;
  source: string;
  as_of: string;
}

/** GET /api/fa/{id}/restatements. */
export interface Restatements {
  status: string;
  reason?: string | null;
  items: RestatementItem[];
  total: number;
  material_count: number;
  as_of?: string | null;
  source?: string;
}

export type FaCell = Val<string> & {
  restatement?: RestatementCell;
  tag?: string;
  filing_url?: string;
  accession?: string;
  derived?: string;
  conflict?: boolean;
};

export interface FaLine {
  key: string;
  label: string;
  statement: Statement;
  cells: Record<string, FaCell>;
}

/** Body from schema.gen.ts (GET /api/fa/{id}/statements); its rows are PROPOSED (schema types lines as Record). */
export type Statements = Omit<StatementsWire, "lines"> & { lines: FaLine[] };

export interface RatioRow {
  key: string;
  label: string;
  value: Val<string>;
  format: string;
}

/** Body from schema.gen.ts (GET /api/fa/{id}/ratios); its rows are PROPOSED (schema types rows as Record). */
export type Ratios = Omit<RatiosWire, "rows"> & { rows: RatioRow[] };

export interface OwnershipSummary {
  rows: { key: string; label: string; value: Val<string> }[];
  as_of: string;
}

// OWN
export interface HolderRow {
  filer_name: Val<string>;
  shares: Val<string>;
  pct_outstanding: Val<string>;
  value_usd: Val<string>;
  chg_shares: Val<string>;
  chg_pct: Val<string>;
  filed_at: Val<string>;
  filing_url?: string;
}

/** Body from schema.gen.ts (GET /api/fa/{id}/holders); its rows are PROPOSED (schema types rows as Record). */
export type Holders = Omit<HoldersWire, "rows"> & { rows: HolderRow[] };

export interface InsiderRow {
  tx_date: Val<string>;
  name: Val<string>;
  role: Val<string>;
  code: Val<string>;
  shares: Val<string>;
  price: Val<string>;
  owned_after: Val<string>;
  filing_url?: string;
}

/** Body from schema.gen.ts (GET /api/fa/{id}/insiders); its rows are PROPOSED (schema types rows as Record). */
export type Insiders = Omit<InsidersWire, "rows"> & { rows: InsiderRow[] };

export interface ShortInterest {
  short_interest: Val<string>;
  pct_float: Val<string>;
  days_to_cover: Val<string>;
  settlement_date: string;
  as_of: string;
}

// GP
// date, open, high, low, close, volume. A null value was not supplied by the source.
export type Bar = [string, string | null, string | null, string | null, string | null, string | null];

export interface PriceBars {
  bars: Bar[];
  source: string;
  adjusted: boolean;
  as_of: string;
}

// DES
export interface Profile {
  name: Val<string>;
  sector: Val<string>;
  industry: Val<string>;
  exchange: Val<string>;
  currency: Val<string>;
  fiscal_year_end: Val<string>;
  employees: Val<string>;
  description: Val<string>;
  website: Val<string>;
  as_of?: string;
}

export interface Instrument {
  ticker: Val<string>;
  cik: Val<string>;
  figi: Val<string>;
  composite_figi: Val<string>;
  security_type: Val<string>;
  provider_symbols: Record<string, Val<string>>;
  as_of?: string;
}

export interface Locations {
  rows: { kind: "hq" | "manual"; label: string; address: string; lat?: string; lon?: string; source: string }[];
  as_of?: string;
}

export interface EtfHolding {
  symbol: string;
  name: string | null;
  weight: string;
}

export interface EtfSector {
  sector: string;
  weight: string;
}

export interface EtfMetrics {
  expense_ratio: Val<string>;
  aum: Val<string>;
  nav: Val<string>;
  premium_discount: Val<string>;
  distribution_yield: Val<string>;
  category: Val<string>;
  fund_family: Val<string>;
  benchmark_index: Val<string>;
  top_holdings: Val<EtfHolding[]>;
  sector_weights: Val<EtfSector[]>;
  as_of?: string;
}

// DCF
export type WhatIfUnit = "pct" | "x" | "usd" | "m" | "year";

export interface WhatIfInput {
  key: string;
  label: string;
  value: string;
  unit: WhatIfUnit;
}

export interface WhatIfDefaults {
  inputs: WhatIfInput[];
  /** The engine's yearly value per path driver (decimal strings), the starting point for dragging. */
  paths: Record<string, string[]>;
  as_of: string;
}

export interface WhatIfResult {
  wacc: Val<string>;
  fair_value: Val<string>;
  enterprise_value: Val<string>;
  rows: { year: string; fcf: Val<string>; pv: Val<string> }[];
  as_of: string;
}
