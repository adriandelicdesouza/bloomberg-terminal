// SURF page keys (SEC-SURF.md, "Keys"). Each returns the navigation its key means.
import type { RouteCtx } from "../../../codes/route";
import { getParam, info, nav, setParam } from "../shared/query";

/** M: moneyness and delta (moneyness is the default, so it is left out of the URL). */
export function toggleAxis(r: RouteCtx) {
  return nav(setParam(r, "axis", getParam(r, "axis") === "delta" ? null : "delta"));
}

/** E: tenors (default) and listed expiries. */
export function toggleExp(r: RouteCtx) {
  return nav(setParam(r, "exp", getParam(r, "exp") === "listed" ? null : "listed"));
}

/** C: the chain, OPT, with the current expiry. */
export function toChain(r: RouteCtx) {
  if (r.kind !== "security") return info("C needs a security");
  const expiry = getParam(r, "expiry");
  return nav({ kind: "security", sec: r.sec, func: "OPT", query: expiry ? `expiry=${encodeURIComponent(expiry)}` : "" });
}

/** P: 3.8 Prices. */
export function toPrices(r: RouteCtx) {
  if (r.kind !== "security") return info("P needs a security");
  return nav({ kind: "security", sec: r.sec, func: "SURF", sub: "3.8", query: "" });
}

/** 0: reset the view's query (axis, expiry mode, as-of, calculator prefill). */
export function resetView(r: RouteCtx) {
  let next = setParam(r, "axis", null);
  next = setParam(next, "exp", null);
  next = setParam(next, "asof", null);
  next = setParam(next, "calc", null);
  return nav(next);
}

/** T: the stored-dates list is the Date selector, which is not yet on this page's keyboard path. */
export function storedDates() {
  return info("Stored dates: use the Date selector (not yet on the keyboard)");
}
