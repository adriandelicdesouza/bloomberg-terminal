# State and data

Extends [06-frontend.md § State handling](../06-frontend.md#state-handling) and [§ API contracts](../06-frontend.md#api-contracts).

## Library choices

| Concern | Choice | Status |
|---|---|---|
| Router | **No router library.** The code registry plus `app/web/src/shell/history.ts` (pushState, popstate, URL parse) is the router | Proposed in [O17](../01-decisions.md#o17); this spec builds on it. Recommendation: approve ([FQ1](open-questions.md#fq1)) |
| Data grid | **No data-grid library.** `DataTable` over real `<table>` elements, with the 500-row rule in [components.md](components.md#datatable) | O17; recommendation as above |
| Server state | `@tanstack/react-query` | Approved ([O15](../01-decisions.md#o15)) |
| Client state | A small store built on React's `useSyncExternalStore` in `app/web/src/shell/store.ts`. No store library | No new dependency |
| Charts | ECharts + echarts-gl | [O3](../01-decisions.md#o3), see [charts.md](charts.md) |
| Map | maplibre-gl | O15 |

## Client state

One store, `ShellState`:

```ts
interface ShellState {
  line: string;                       // command line text
  message: { text: string; kind: "error" | "info" } | null;
  stack: HistoryEntry[]; idx: number; // see commands.md#history
  route: RouteCtx;                    // parsed current route
  recall: string[];                   // command recall (Up/Down), max 50
  token: { present: boolean };        // never the token value
}
```

- Page-local view state that changes what is shown (axis, expiry mode, side, as-of, sort, lookback, selected expiry) lives **in the URL query** and is read with `useQueryParam(name, default)`. It is not in the store, so reload, deep links and back/forward restore it.
- Purely transient UI state (menu open, hover point) is component state.

## Server state: query keys and stale times

Query keys are `[group, ...path, params]`, e.g. `["pf", "holdings"]`, `["surface", "AAPL", {asof: "live", side: "mid"}]`. Stale times follow the job cadence ([05](../05-data-sources-and-jobs.md#schedule-d20)); `refetchInterval` only where the data changes intraday.

| Group | Routes | `staleTime` | `refetchInterval` | Notes |
|---|---|---|---|---|
| `instruments` | `/api/instruments/resolve`, `/{id}` | 24 h | — | Resolve cached for the session |
| `quote` | `/api/instruments/{id}/quote` | 15 s | 60 s while visible | Or `/ws/prices` where it exists |
| `pf` | `/api/pf/summary`, `/holdings`, `/allocation`, `/warnings` | 60 s | 60 s while visible | Invalidated by any trade write |
| `trades` | `/api/trades`, `/api/orders` | 0 (always refetch on mount) | — | Invalidated by writes |
| `wl` | `/api/wl` | 60 s | — | Invalidated by WL writes |
| `val` | `/api/val/{id}/latest`, `/runs`, `/audit`, `/signals` | 10 min | — | Nightly job |
| `options` | `/api/options/{id}/expiries`, `/chain` | 60 s | 5 min while visible | Delayed quotes |
| `surface` | `/api/surface/{id}`, `/term`, `/ivhv`, `/skew`, `/forwards`, `/dividends`, `/prices`, `/richcheap` | 10 min (stored) / 60 s (live) | — | `asof` in key |
| `fa` | `/api/fa/{id}/statements`, `/ratios`, `/ownership`, `/insiders`, `/short` | 1 h | — | Daily filings job |
| `rates` | `/api/rates/curve`, `/key` | 30 min | — | |
| `wirp` | `/api/pred/fomc` | 60 s | 5 min while visible | Venue prices move intraday |
| `pred` | `/api/pred/markets` | 60 s | 5 min while visible | |
| `econ` | `/api/econ/series/{id}`, `/observations`, `/dashboards` | 1 h | — | |
| `fx` | `/api/fx/candles`, `/ledger`, `/status` | 60 s | 5 min while FX open | |
| `geo` | `/api/geo/*` | per route (proxy sets `Cache-Control`) | — | |
| `jobs` | `/api/jobs`, `/health`, `/flags`, `/dq` | 15 s | 30 s while visible | |
| `alerts` | `/api/alerts/*` | 30 s | 60 s | M5 |
| `news` | `/api/news` | 5 min | 5 min | M5 |
| `ai` | `/api/ai/drafts` | 30 s | — | M6 |

- `retry`: 2 for GET with exponential backoff (1 s, 4 s); never for writes.
- `refetchOnWindowFocus`: true for `quote`, `pf`, `jobs`; false elsewhere.
- **WebSocket:** today's `/ws/prices` is kept for strip quotes where the backend serves it. The quote hook prefers the socket and falls back to polling; a closed socket shows the strip as `stale` after 2 missed intervals.

## Writes

Writes: trades (`POST /api/trades`, correction `POST /api/trades/{id}/reverse`), orders (`PUT /api/orders/{id}`), watchlist (`POST`/`DELETE /api/wl/{id}`), alerts (M5), draft approval (M6), settings that live server-side (none in M3).

- **Token.** One fetch wrapper (`app/web/src/api/client.ts`) adds `X-Terminal-Token` to non-GET same-origin `/api/*` calls when a token is stored. On `401 {detail: {code: "auth_required"}}` it does **not** prompt with `window.prompt` (today's `auth.js`); it shows `Read only: set the write token with 96 (Settings)` and leaves the form filled. The token is entered on `SET` and kept in `localStorage` key `term.token` (same key as today, so an existing browser keeps working). The UI never displays it after entry, only `Token: set` / `Token: not set`.
- **Confirmed updates, not optimistic.** Financial writes (trades, orders, approvals) wait for the server response, then invalidate the affected query keys (`pf`, `trades`, `quote` strip summary). The submit button shows `Booking…` and is disabled while in flight. Watchlist add/remove may update optimistically and roll back on error, since nothing is computed from it.
- **Idempotency.** Every write sends an `Idempotency-Key` header (UUID generated per form submission), so a double click books once. Backend issue: [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112) and the trades route accept it (flagged in the page file).
- **Server validation only.** The form sends strings; the server validates and returns field errors `{detail: {fields: {qty: "must be > 0"}}}`, which FormField renders.

## The tagged-union value type

```ts
// app/web/src/api/val.ts
export type Status = "ok" | "unavailable" | "warming_up" | "stale";

export type Val<T = string> =
  | { status: "ok"; value: T; source: string; as_of: string; flags?: Flag[] }
  | { status: "stale"; value: T; source: string; as_of: string; reason: string; flags?: Flag[] }
  | { status: "unavailable" | "warming_up"; reason: string; source?: string; as_of?: string };

export type Flag =
  | "stale" | "missing" | "non_us_filer" | "quote_rejected" | "model_mark" | "extrapolated"
  | "warming_up" | "fx_missing" | "conflict" | "venue_gap" | "projected";
```

- `value` is a **decimal string** for money, prices, rates, percentages and Greeks, and an ISO string for dates. `T` is a string-typed record only where the API returns a structured object.
- `stale` carries the last good value (unlike [06](../06-frontend.md#api-contracts), which lists `stale` with `reason` only); the backend returns the value so the UI can show it with a badge. This refines 06 and is flagged on [#112](https://github.com/adriandelicdesouza/bloomberg-terminal/issues/112).
- Helpers: `isOk(v)`, `display(v, fmt)` (formats only `ok` values and returns `n/a` for every other status; a stale value is shown through ValueCell with its badge), `reason(v)`.
- A lint rule (`no-restricted-syntax`) forbids arithmetic operators on values typed `Val` or decimal strings inside `app/web/src/pages/**` and `design/**`; sorting uses `compareDecimal(a, b)` from `format/`, which only orders.

## Generated API types

- `scripts/gen_api_types.py` (ported from ERP) reads the FastAPI OpenAPI schema (`app.api.main:app.openapi()`, no server needed) and writes `app/web/src/api/schema.gen.ts`.
- `npm run gen:api` runs it. CI runs it and fails on `git diff --exit-code app/web/src/api/schema.gen.ts` (the drift check).
- Pages import response types only from `schema.gen.ts`. Where a page needs an endpoint that does not exist yet, the page file proposes its shape and marks it **Proposed**; the backend issue named there adds the Pydantic model, and the page PR regenerates the types. Pages never hand-write a response type.

## Number and date formatting

All in `app/web/src/format/`. Formatters take the API's decimal string and return display text. They **round for display only** using string-based decimal rounding (half-even on the digit string), never `Number` maths on money. Each formatter has a table-driven unit test.

| Formatter | Field types | Rule | Example |
|---|---|---|---|
| `price` | Equity, ETF, bond prices | 2 dp; 4 dp if < 1; thousands separator `,` | `231.40`, `0.8123` |
| `fxRate` | FX rates | 4 dp (JPY pairs 2 dp) | `1.0812` |
| `money` | Market values, P&L, cash (USD or native) | 0 dp in tables; 2 dp in TRD and tooltips; `,` separator | `27,768` |
| `moneyAbbr` | Large totals (Val, volume value) | `K`/`M`/`B`/`T`, 3 dp | `11.153B` |
| `qty` | Quantities | Integer with `,`; up to 4 dp if fractional | `10,000` |
| `pct` | Percent values (API sends percent units, e.g. `"23.6"`) | 1 dp for IV, yields 2 dp, weights 1 dp, with `%` | `23.6%`, `4.18%` |
| `pctChg` | Percent changes | Always signed, 2 dp | `+0.43%`, `-1.40%` |
| `bp` | Rate changes and spreads | Integer, signed, suffix ` bp` in headers only | `+12` |
| `ratePct` | Policy and money-market rates, yields | 2 dp `%`; ranges as `3.50-3.75` | `4.31%` |
| `prob` | Probabilities | Integer `%` | `17%` |
| `pts` | Vol points, probability gaps | 1 dp, signed, ` pts` | `+1.4 pts` |
| `greek` | Delta, gamma, theta, vega, rho | Delta 2 dp signed in the chain, 4 dp in the calculator; gamma 3–4 dp; theta/vega 2–4 dp per page file | `+0.53` |
| `ratio` | Multiples (P/E, IV/HV) | 2 dp, `x` suffix for valuation multiples | `1.08`, `28.4x` |
| `count` | Counts | Integer with `,` | `48,211,904` |
| `millions` | FA statement cells (USD m) | 0 dp, `,`, negatives in parentheses | `(1,234)` |

- **Signs and arrows:** signed formatters always print `+` or `-` (U+2212 is not used, for copy-paste). Arrows `↑`/`↓` are added by ValueCell, not by formatters.
- **Zero:** `0.00` unsigned, colour `text.value`.
- **Unavailable:** formatters are never called on non-ok values; ValueCell prints `n/a`.

Dates and times:

- Stored and sent in UTC (ISO 8601). **Displayed in America/Toronto** using `Intl.DateTimeFormat` with `timeZone: "America/Toronto"`.
- Formats: tables `YYYY-MM-DD`; compact `MM/DD/YY` where the mockup uses it (chain header, as-of); times `HH:MM` 24 h; full stamps `YYYY-MM-DD HH:MM ET`.
- **Delay labels:** quote times carry a suffix letter: `d` delayed (with the delay in the tooltip, e.g. `delayed ~15 min, yfinance`), `e` end-of-day close. Never `r`/real-time.
- As-of stamps on daily data say `12/05 close`. Stored-surface as-of shows the snapshot date and time.
