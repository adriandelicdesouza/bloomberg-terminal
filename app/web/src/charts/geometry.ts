// Chart geometry only: placing a drag handle needs a plain number. Never used for money, and the
// value it places is written back to the form as an exact decimal string (format/fractionToPercentText).
import { fractionToPercentText } from "../format";

/** A decimal fraction as a plain number of percent, for a y position on a chart. */
export function percentForChart(fraction: string): number {
  return Number(fractionToPercentText(fraction));
}
