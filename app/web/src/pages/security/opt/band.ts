// P90 band types and helpers for the OPT chain (the API adds band_meta and contract_id; schema.gen.ts follows the backend).
import type { ChainResponse, ChainRow } from "../shared/types";

export const BANDS = ["p90", "outside_p90", "all"] as const;
export type Band = (typeof BANDS)[number];

export const BAND_LABEL: Record<Band, string> = {
  p90: "P90",
  outside_p90: "Query outside P90",
  all: "All",
};

export interface BandMeta {
  band: Band;
  k_low: string | null;
  k_high: string | null;
  sigma_used: string | null;
  total_count: number;
  filtered_count: number;
}

export type BandChainRow = Omit<ChainRow, "contract_id"> & {
  contract_id?: string | number | null;
  occ_symbol?: string | null;
};
export type BandChainResponse = Omit<ChainResponse, "rows"> & {
  rows: BandChainRow[];
  band_meta?: BandMeta | null;
};

/** The band in the URL; anything unknown means the default, p90. */
export function parseBand(v: string | null | undefined): Band {
  return (BANDS as readonly string[]).includes(v ?? "") ? (v as Band) : "p90";
}

export function bandSummary(m: BandMeta): string {
  const range = m.k_low && m.k_high ? ` strikes ${m.k_low} to ${m.k_high}` : "";
  const sigma = m.sigma_used ? `, sigma ${m.sigma_used}` : "";
  return `${BAND_LABEL[m.band]}: showing ${m.filtered_count} of ${m.total_count} contracts${range}${sigma}`;
}
