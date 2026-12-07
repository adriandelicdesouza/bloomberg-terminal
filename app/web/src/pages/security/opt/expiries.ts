// The expiries OPT has loaded, so the page key X can step to the next one. OptPage sets it.
// Module state is used only because a page key runs from the route alone (codes.ts PageKey.run).
export const expiryCache: { dates: string[] } = { dates: [] };
