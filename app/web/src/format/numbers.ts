// Display formatters (docs/spec/frontend/state-and-data.md, "Number and date formatting").
// Input: the API's decimal string. Output: display text. Rounding is half-even on the digits.
// Formatters are never called on non-ok values; ValueCell prints "n/a" and adds arrows.
import { groupInt, isZero, parseDec, render, roundDec, shiftLeft, shiftRight } from "./decimal";

/** Equity, ETF and bond prices: 2 dp, or 4 dp when the absolute value is below 1. */
export function price(s: string): string {
  const d = parseDec(s);
  const dp = d.int === "0" && !isZero(roundDec(d, 4)) ? 4 : 2;
  return render(s, { dp, group: true });
}

/** FX rates: 4 dp; JPY pairs 2 dp. */
export function fxRate(s: string, pair = ""): string {
  return render(s, { dp: /JPY/i.test(pair) ? 2 : 4 });
}

/** Market values, P&L and cash: 0 dp in tables; pass dp 2 for TRD and tooltips. */
export function money(s: string, dp: 0 | 2 = 0): string {
  return render(s, { dp, group: true });
}

const UNITS: [number, string][] = [
  [12, "T"],
  [9, "B"],
  [6, "M"],
  [3, "K"],
];

/** Large totals: K/M/B/T with 3 dp ("11.153B"). Below 1,000: whole number. */
export function moneyAbbr(s: string): string {
  const d = parseDec(s);
  for (const [places, unit] of UNITS) {
    if (d.int.length > places) {
      const r = roundDec(shiftLeft(d, places), 3);
      if (r.int.length > 3 && places < 12) {
        // Rounding carried into the next unit (999.9996K -> 1.000M).
        const up = UNITS.find(([p]) => p === places + 3) ?? [places, unit];
        return `${render(sign(d) + shiftText(d, up[0]), { dp: 3 })}${up[1]}`;
      }
      return `${render(sign(d) + shiftText(d, places), { dp: 3 })}${unit}`;
    }
  }
  return render(s, { dp: 0, group: true });
}

function sign(d: { neg: boolean }): string {
  return d.neg ? "-" : "";
}

function shiftText(d: ReturnType<typeof parseDec>, places: number): string {
  const x = shiftLeft(d, places);
  return x.frac ? `${x.int}.${x.frac}` : x.int;
}

/** Quantities: integer with separators; up to 4 dp when fractional. */
export function qty(s: string): string {
  return render(s, { dp: 4, group: true, trimZeros: true });
}

export type PctKind = "iv" | "yield" | "weight";

/** Percent values in percent units ("23.6" -> "23.6%"): IV 1 dp, yields 2 dp, weights 1 dp. */
export function pct(s: string, kind: PctKind = "weight"): string {
  return `${render(s, { dp: kind === "yield" ? 2 : 1, group: true })}%`;
}

/**
 * A volatility the surface routes send as a fraction ("0.236") shown as a percent ("23.6%"). The shift is exact
 * decimal-string arithmetic, so no float is involved. `signed` is for differences such as risk reversals.
 */
export function ivPct(s: string, dp = 1, signed = false): string {
  const d = shiftRight(parseDec(s), 2);
  const r = roundDec(d, dp);
  const body = r.frac ? `${groupInt(r.int)}.${r.frac}` : groupInt(r.int);
  if (r.neg && !isZero(r)) return `-${body}%`;
  return `${signed && !isZero(r) ? "+" : ""}${body}%`;
}

/** Percent changes: always signed, 2 dp. */
export function pctChg(s: string): string {
  return `${render(s, { dp: 2, signed: true, group: true })}%`;
}

/** Rate changes and spreads in basis points: signed integer. `suffix` for headers. */
export function bp(s: string, suffix = false): string {
  return render(s, { dp: 0, signed: true, group: true }) + (suffix ? " bp" : "");
}

/** Policy and money-market rates and yields, in percent units: 2 dp with %. */
export function ratePct(s: string): string {
  return `${render(s, { dp: 2 })}%`;
}

/** A target range such as "3.50-3.75" (percent units). */
export function rateRange(lo: string, hi: string): string {
  return `${render(lo, { dp: 2 })}-${render(hi, { dp: 2 })}`;
}

/** Probabilities in percent units: integer %. */
export function prob(s: string): string {
  return `${render(s, { dp: 0 })}%`;
}

/** Vol points and probability gaps: signed, 1 dp, " pts". */
export function pts(s: string): string {
  return `${render(s, { dp: 1, signed: true })} pts`;
}

/** Greeks: dp per page (delta 2 in the chain, 4 in the calculator); delta is signed. */
export function greek(s: string, dp = 2, signed = false): string {
  return render(s, { dp, signed });
}

/** Ratios: 2 dp; `multiple` adds the x suffix for valuation multiples. */
export function ratio(s: string, multiple = false): string {
  return render(s, { dp: 2, group: true }) + (multiple ? "x" : "");
}

/** Counts: integer with separators. */
export function count(s: string): string {
  return render(s, { dp: 0, group: true });
}

/** FA statement cells already in millions: 0 dp, separators, negatives in parentheses. */
export function millions(s: string): string {
  const r = roundDec(parseDec(s), 0);
  const body = groupInt(r.int);
  return r.neg ? `(${body})` : body;
}

/** Decimal text from a Dec, exactly. */
function decText(d: { neg: boolean; int: string; frac: string }, dp: number): string {
  return render(`${d.neg ? "-" : ""}${d.int}${d.frac ? `.${d.frac}` : ""}`, { dp });
}

/** A decimal fraction ("0.236") as percent-unit text ("23.6000"), exact. Used by the DCF drag handles. */
export function fractionToPercentText(fraction: string): string {
  return decText(shiftRight(parseDec(fraction), 2), 4);
}

/** Percent-unit text ("23.6") back to a decimal fraction ("0.2360"), exact. */
export function percentTextToFraction(text: string): string {
  return decText(shiftLeft(parseDec(text), 2), 4);
}

/** Dollars (decimal text) shown in USD millions, exactly: a shift of six places, then 0 dp with separators. */
export function usdMillions(s: string): string {
  const d = shiftLeft(parseDec(s), 6);
  return millions(`${d.neg ? "-" : ""}${d.int}${d.frac ? `.${d.frac}` : ""}`);
}
