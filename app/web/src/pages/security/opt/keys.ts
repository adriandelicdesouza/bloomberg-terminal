// OPT page keys (SEC-OPT.md, "Keys"). Each returns the navigation its key means.
import type { RouteCtx } from "../../../codes/route";
import { expiryCache } from "./expiries";
import { cycle, getParam, info, nav, setParam } from "../shared/query";

export const SIDES = ["both", "calls", "puts"] as const;

/** X: next listed expiry in the loaded order; from the nearest when none is chosen yet. */
export function nextExpiry(r: RouteCtx): ReturnType<typeof nav> | ReturnType<typeof info> {
  const dates = expiryCache.dates;
  if (dates.length === 0) return info("No listed expiries loaded yet");
  const current = getParam(r, "expiry") ?? dates[0];
  const i = dates.indexOf(current ?? "");
  const next = dates[(i + 1) % dates.length];
  return nav(setParam(r, "expiry", next ?? null));
}

/** C: puts, calls and both, in turn. */
export function nextSide(r: RouteCtx) {
  const next = cycle(SIDES, getParam(r, "type") ?? "both");
  return nav(setParam(r, "type", next === "both" ? null : next));
}

/** 0: back to the nearest expiry (no expiry in the URL). */
export function nearestExpiry(r: RouteCtx) {
  return nav(setParam(r, "expiry", null));
}
