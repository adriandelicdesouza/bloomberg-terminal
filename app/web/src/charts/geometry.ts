// Chart geometry only: placing a drag handle needs a plain number. Never used for money, and the
// value it places is written back to the form as an exact decimal string (format/fractionToPercentText).
import { fractionToPercentText } from "../format";

/** A decimal fraction as a plain number of percent, for a y position on a chart. */
export function percentForChart(fraction: string): number {
  return Number(fractionToPercentText(fraction));
}

/** A date on a time axis as epoch milliseconds (chart geometry only). */
export function epochMs(isoDate: string): number {
  return Date.parse(isoDate);
}

/** Percent-unit text ("23.6") as a plain number, for chart geometry only. */
export function pctNumber(percentText: string): number {
  return Number(percentText);
}

/** The ISO date `years` after `isoDate`, same month and day (chart x positions for forecast years). */
export function yearsAfter(isoDate: string, years: number): string {
  return `${Number(isoDate.slice(0, 4)) + years}${isoDate.slice(4)}`;
}

/**
 * A decimal string as a JS number, for drawing positions only (bar lengths, scale ends). Never for a value
 * shown as a result or sent back to the API: those stay strings.
 */
export function plotNumber(decimal: string | undefined): number | undefined {
  if (decimal === undefined) return undefined;
  const n = Number(decimal.trim());
  return Number.isFinite(n) ? n : undefined;
}
