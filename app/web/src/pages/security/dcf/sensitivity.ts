// Sensitivity: each input moved down and up by a fixed relative step, valued by the API calculator.
// The browser only builds the input variants and draws the returned values. It computes no value.
import { plotNumber } from "../../../charts/geometry";
import type { WhatIfInput } from "../types";
import { CHART_DRIVER_KEYS } from "./Scenarios";

export const SENSITIVITY_STEP = 0.1;

export interface Variant {
  key: string;
  label: string;
  side: "low" | "high";
  values: Record<string, string>;
}

/** Variants for every numeric form input: value x (1 - step) and value x (1 + step). Year inputs are not moved. */
export function sensitivityVariants(inputs: WhatIfInput[], values: Record<string, string>, step = SENSITIVITY_STEP): Variant[] {
  const out: Variant[] = [];
  for (const input of inputs) {
    if (input.unit === "year" || (CHART_DRIVER_KEYS as readonly string[]).includes(input.key)) continue;
    const base = values[input.key] ?? input.value;
    const n = plotNumber(base);
    if (n === undefined) continue;
    out.push({ key: input.key, label: input.label, side: "low", values: { ...values, [input.key]: fmt(n * (1 - step)) } });
    out.push({ key: input.key, label: input.label, side: "high", values: { ...values, [input.key]: fmt(n * (1 + step)) } });
  }
  return out;
}

/** Decimal string with at most 8 fractional digits and no trailing zeros, so it passes the input's shape check. */
export function fmt(n: number): string {
  const s = n.toFixed(8).replace(/\.?0+$/, "");
  return s === "-0" || s === "" ? "0" : s;
}

export interface SensitivityRow {
  key: string;
  label: string;
  low?: string;
  high?: string;
}

/** Group the two sides of each input into one row, keeping the input order. */
export function sensitivityRows(variants: Variant[], values: Map<string, string>): SensitivityRow[] {
  const rows = new Map<string, SensitivityRow>();
  for (const v of variants) {
    const row = rows.get(v.key) ?? { key: v.key, label: v.label };
    const value = values.get(variantId(v));
    if (v.side === "low") row.low = value;
    else row.high = value;
    rows.set(v.key, row);
  }
  return [...rows.values()];
}

export function variantId(v: Variant): string {
  return `${v.key}:${v.side}`;
}
