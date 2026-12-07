// Response shapes for the SURF and OPT routes.
// PROPOSED: the routes belong to #214 (options) and #215 (surface). Their Pydantic models are not in
// api/schema.gen.ts yet, so these shapes mirror docs/spec/frontend/pages/SEC-OPT.md and SEC-SURF.md
// until `npm run gen:api` includes them. Replace with generated types then.
import type { Val } from "../../../api/val";

export interface ExpiryRow {
  date: string;
  days: number;
  listed: boolean;
}
export interface ExpiriesResponse {
  expiries: ExpiryRow[];
  source: string;
  as_of: string;
}

export interface ChainRow {
  label: string;
  bid: Val;
  ask: Val;
  mid: Val;
  model: Val;
  iv: Val;
  gap: Val;
  delta: Val;
  gamma: Val;
  theta: Val;
  vega: Val;
  quote_status: Val;
}
export interface InputRow {
  label: string;
  value: Val;
  source: string;
  as_of: string;
}
export interface SummaryRow {
  label: string;
  value: Val;
}
export interface ChainResponse {
  rows: ChainRow[];
  inputs: InputRow[];
  summary: SummaryRow[];
  as_of: string;
  delayed: boolean;
}

export interface SurfaceHeader {
  iv30: Val;
  iv_rank: Val;
  iv_pctl: Val;
  source: string;
  as_of: string;
}
export interface SurfaceGridResponse {
  header: SurfaceHeader;
  rows: string[];
  cols: string[];
  cells: Val[][];
  legend: { min: string; max: string };
}

export interface TermPoint {
  tenor: string;
  iv: Val;
}
export interface SmilePoint {
  x_label: string;
  iv: Val;
}
export interface TermResponse {
  term: TermPoint[];
  smile: SmilePoint[];
  structure: Val;
  ratio_3m_30d: Val;
  spread_pts: Val;
}

export interface IvHvMeasure {
  label: string;
  value: Val;
}
export interface IvHvResponse {
  measures: IvHvMeasure[];
}

export interface RichCheapRow {
  ticker: Val;
  iv30: Val;
  iv_rank: Val;
  iv_pctl: Val;
  verdict: Val;
  term_30_90: Val;
  skew_25d: Val;
  hv20: Val;
  iv_hv: Val;
}
export interface RichCheapResponse {
  rows: RichCheapRow[];
  as_of: string;
}

export interface PriceResponse {
  price: Val;
  delta: Val;
  gamma: Val;
  theta: Val;
  vega: Val;
  rho: Val;
}
