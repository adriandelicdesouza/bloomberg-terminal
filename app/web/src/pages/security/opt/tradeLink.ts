// Shared helpers for one-click TRD navigation from OPT chain, Disparity Scanner, and ContractDetail (#678).
import type { WireVal } from "../../../api/val";
import { fromWire } from "../../../api/val";
import type { RouteCtx } from "../../../codes/route";
import { compareDecimal } from "../../../format";

export interface TradePrefill {
  instrument: string;
  side?: "BUY" | "SELL";
  price?: string | null;
}

/** Extract string value from a WireVal when status is ok or stale. */
export function wireStr(w: WireVal | undefined | null): string | null {
  if (!w) return null;
  const v = fromWire(w);
  return v.status === "ok" || v.status === "stale" ? String(v.value) : null;
}

/**
 * Suggest BUY when CHEAP / gap < 0 / mid < model, SELL when RICH / gap > 0 / mid > model.
 * Returns undefined when no disparity is present.
 */
export function suggestedSide({
  signal,
  gap,
  mid,
  model,
}: {
  signal?: string | null;
  gap?: string | null;
  mid?: string | null;
  model?: string | null;
}): "BUY" | "SELL" | undefined {
  const sig = signal?.trim().toUpperCase();
  if (sig === "CHEAP") return "BUY";
  if (sig === "RICH") return "SELL";
  if (gap !== null && gap !== undefined && gap.trim() !== "") {
    try {
      const cmp = compareDecimal(gap, "0");
      if (cmp !== 0) return cmp < 0 ? "BUY" : "SELL";
    } catch {
      // ignore non-decimal gap strings
    }
  }
  if (mid !== null && mid !== undefined && mid.trim() !== "" && model !== null && model !== undefined && model.trim() !== "") {
    try {
      const cmp = compareDecimal(mid, model);
      if (cmp !== 0) return cmp < 0 ? "BUY" : "SELL";
    } catch {
      // ignore non-decimal price strings
    }
  }
  return undefined;
}

/** Build a global TRD RouteCtx with prefilled query parameters. */
export function trdRoute(prefill: TradePrefill): RouteCtx {
  const params = new URLSearchParams();
  params.set("instrument", prefill.instrument);
  if (prefill.side) params.set("side", prefill.side);
  if (prefill.price !== null && prefill.price !== undefined && prefill.price.trim() !== "") {
    params.set("price", prefill.price.trim());
  }
  return { kind: "global", code: "TRD", query: params.toString() };
}
