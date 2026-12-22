# 06 Frontend

[design/README.md](design/README.md) is the approved look and code list, and stays the source of truth. This file adds the principles, the registry, the page inventory and the contracts. The detailed frontend spec is in [frontend/](frontend/README.md): tokens, components, the command grammar, charts, state and data, tests, one file per page, and the open frontend questions. The mockup ([design/terminal-mockup.dc.html](design/terminal-mockup.dc.html), private artifact https://claude.ai/artifact/2hpVmMcNjMAa6A12Tn3wyR) is described in words below, because agents may not be able to open it. Every number in it is sample data.

## Principles ([D16](01-decisions.md#d16)–[D19](01-decisions.md#d19))

**Look:**
- Pure black background.
- Compact monospace font, tight line height, dense layout.
- Amber labels (#FFA028) with `NN) Field` row numbers. White values.
- Changes always carry a sign or arrow as well as colour: green #2EE85A up, red #FF3B3B down.
- Panel headers are amber bars with black bold text and ▾.
- Table column headers are #2B2B2B.

**Accessibility:**
- Contrast is at least 4.5:1, checked in a unit test over the token palette.
- Colour is never the only signal.
- Tables are real `<table>` elements with header cells. Focus is visible.
- The command line has an accessible label ("Terminal command line"), even though it shows no placeholder.

**Data and calculation:**
- **No financial calculations in the browser** (ERP D25). The UI formats numbers that the API returns as decimal strings.
- **No fake data.** Unavailable data renders an explicit "unavailable" or "warming up" state with the reason, never a placeholder number. Samples appear only in tests and Storybook-style fixtures labelled "SAMPLE DATA".

**Charts:**
- One chart library ([O3](01-decisions.md#o3)). Never TradingView ([D18](01-decisions.md#d18)).

## Chrome (every page)

From top to bottom:

1. **Command line.** One input across the top, prefixed `>`, with no placeholder and no autocomplete. Enter runs the line. An unknown code shows `Unknown code X (type HELP)` in the message area.
2. **Title bar.**
   - Left: an amber context block, for example `AAPL US Equity`, `Portfolio USD`, `EURUSD Curncy`, `US Rates`, `Fed Funds`, `Markets` or `System`.
   - Middle: the numbered actions `94) Back`, `95) Export` and `96) Settings`.
   - Right: a red block naming the function, for example `Valuation`, `Portfolio Overview`, `Trades and Orders`, `FX Research`, `Scheduler and Health`, `Rates and Curves`, `Rate Probabilities`, `Prediction Markets` or `Command Codes`.
3. **Subtitle.** An amber line, for example the company name and identifier on a security, or `MAIN ACCOUNT · BASE CCY USD` on PORT.
4. **Strip.**
   - **Security pages** show the two-line quote strip:
     - Line 1: ticker and exchange, currency, an arrow with last and change, bid/ask with venue letters (`N231.38/231.42N`), and size.
     - Line 2: `At`, `Vol`, `O`, `H`, `L`, `Val`.
     - Quotes are delayed or end-of-day and say so. They are never labelled real-time.
   - **Other pages** show the portfolio strip: `PORT USD` NAV, day P&L with arrow and %, total P&L, cash and key rates (UST10 and others).
5. **Function tabs**, only inside a function that has them. They are numbered grey tabs, and the active tab is lighter.
6. **Page body**: panels with amber headers.
7. **Status bar**: key hints for this page (its available codes), the message area, and a breadcrumb of the last five pages (`PORT › AAPL VAL › AAPL SURF 3.2`).

## Navigation behaviour ([D17](01-decisions.md#d17))

**Keys:**
- **Enter** runs the command line.
- **Esc** clears a non-empty line. On an empty line it goes back.
- **`BACK`** and **`94`** go back.

**Codes:**
- **Numbers** open numbered tabs and sub-tabs inside the current function: `3` opens the third tab, and `3.2` opens SURF sub-tab 2.
  - Numbers can also refer to numbered rows. `NN` on a page with numbered rows opens that row's link.
  - A number with no meaning on the page shows a message.
- **Page-local single letters**, such as `C`, `P`, `M`, `E`, `0` and `T` on SURF, are handled by the page before global codes. They are listed in the page's hints.

**Mouse:**
- Every tab, numbered row, table link, toggle and HELP code is a link or button that dispatches the same command string as typing it.
- There are no global tab bars or button rows.

**History:**
- The app keeps a stack of `{code, params}` entries.
- Each navigation pushes a URL (`/AAPL/SURF/3.2`, `/PORT`), so browser back and forward move through the same stack.
- Reloading a URL restores the page.

## Code registry

One registry module, `app/web/src/codes/registry.ts`. Each tool registers its own entries:

```text
register({
  code: "SURF",              // mnemonic
  scope: "security",         // "global" | "security"
  tab?: 3,                   // security tab number
  subtabs?: [...],           // numbered sub-tabs
  title: "Vol Surface",      // red function block text
  hints: ["C chain", ...],   // status-bar hints
  page: lazy(() => import("../pages/security/Surf")),
  aliases?: ["GIS"],
})
```

**Parser rules**, in order:

1. Page-local keys.
2. Numbers and `n.m` (tabs, sub-tabs and rows on the current page).
3. Global codes.
4. `<TICKER> <CODE>`.
5. A bare `<TICKER>`, which opens the security's tab 1.

Tickers match `^[A-Z0-9.^=-]{1,12}$` after upper-casing, and resolve through `/api/instruments/resolve`. Index shorthands such as `SPX` keep today's alias map (PR #37).

HELP is generated from the registry, so a newly registered code appears there automatically.

## Code table

This is the initial table. **Security tabs** follow the seed mockup's six. SURF sub-tab numbering is [O6](01-decisions.md#o6).

| Code | Opens | Milestone |
|---|---|---|
| `<TICKER>`, or `1` on a security | Security → `1) Valuation` (VAL) | M3 |
| `<TICKER> OPT`, or `2` | `2) Options`: chain, model versus market, IV, Greeks | M3 |
| `<TICKER> SURF`, or `3` | `3) Vol Surface`: sub-tabs `3.1` Vol Table, `3.2` 3D Surface, `3.3` Smile, `3.4` Term, `3.5` Skew, `3.6` Forwards, `3.7` Dividends, `3.8` Prices | M3 |
| `<TICKER> DES`, or `4` | `4) Description`: profile, identifiers, locations | M3 |
| `<TICKER> FA`, or `5` | `5) Financials`: statements from XBRL (each cell links to its filing and tag), ratios and quality, short interest | M3 |
| `<TICKER> OWN`, or `6` | `6) Ownership`: 13F holders, Form 4 insiders | M3 |
| `<TICKER> GP` | Price chart (the history graph on the security page) | M3 |
| `PORT` | Portfolio | M3 |
| `TRD` | Trades and orders | M3 |
| `WL` | Watchlist | M3 |
| `FX` | Forex research | M3 |
| `RATES` | Treasury curve, key rates and spreads | M3 |
| `WIRP` | Fed rate probabilities by meeting | M3 |
| `PRED` | Prediction markets | M3 |
| `ECO` | Economic data | M3 |
| `VOLS` | Vol rich/cheap screener | M3 |
| `GEO` (alias `GIS`, [O7](01-decisions.md#o7)) | GIS map inside the terminal chrome | M3 |
| `JOBS` | Scheduler and health | M3 (data from M4) |
| `ALRT` | Alerts and warnings | M5 |
| `NEWS` | Headlines | M5 |
| `AI` | AI drafts awaiting approval | M6 |
| `HELP` | Clickable code list | M3 |
| `BACK`, `94`, Esc | Previous page | M3 |

`GP` appears in D17 but not in the seed. It is kept as a security code that is not numbered as a tab.

## Page inventory

The mockup screens are described here in words. Panel names are the amber headers.

### PORT: Portfolio Overview

- **Strip:** the portfolio strip.
- **Holdings - Based on Ledger.** The table columns are:
  - `#`, Security, Class, Qty, Curr, Last;
  - Mkt Val USD;
  - Day P&L and Total P&L (signed, with arrows);
  - FV Gap (engine fair value against price, from the latest `val.runs`);
  - TP / SL.

  Each row number and security links to that security's VAL. Totals are in USD.
- **Allocation vs Target.** By class, currency and group. Shows current, target and difference.
- **Holding Warnings.** Lines such as "SHOP within 2.1% of stop-loss 98.00" and "AAPL 250C expires in 12 days", under the banner "Notifications paused (development)" ([D21](01-decisions.md#d21)).

### TRD: Trades and Orders

- **New Trade** form:
  - account, security (resolved through the registry), side (BUY/SELL), quantity, price, currency (defaulting to the instrument's), trade date, fees;
  - FX to USD (pre-filled from `fx_daily` and editable, with its source shown);
  - optional TP and SL levels.

  Submission needs the write token or LAN trust. Validation is server-side.
- **Trades and Orders** table:
  - Date, Security, Side, Qty, Price, Curr, FX to USD, USD value;
  - TP / SL with status (`active`, `tp_hit`, `sl_hit`);
  - a correction action that creates a reversing trade.

### Security page: tab 1 VAL (Valuation)

- **Export (#718).** Two links under the panels download a per-ticker tear sheet (PDF) and a valuation workbook (XLSX) from `GET /api/val/{instrument_id}/export/{pdf|xlsx}`. Both are built server-side from the VAL `latest` payload and the stored `val.runs` row, with no new valuation maths. Each number keeps its source and as-of date. With no usable valuation the file says "Unavailable" and gives the reason. The writers use only the standard library, because O15 approves no XLSX or PDF library.

- **Valuation.**
  - The engine fair value per share against the prior run and the current price.
  - The belief band (10–90%) as a horizontal band, with the price marked.
  - The key inputs, each with source and timestamp.
- **Audit and Signals.**
  - Measure, Value, Gap, Check rows, for example `erp_engine 240.65 — AUTH`, `dcf_core 230.80 −4.09% PASS`, belief median, and prior run ([04](04-engines-and-analytics.md#engine-audit-reframed)).
  - Then the signal families and the verdict.
- **AI Narrative (Draft).** The latest draft for this name, labelled as a draft with model and time. Text only; no numbers come from AI.

### Tab 2 OPT (Options)

- An expiry selector.
- The chain table:
  - Strike, then Bid, Ask, Mid, IV % for calls and puts;
  - Model price and the model − market gap;
  - Delta, Gamma, Theta and Vega;
  - quote status, where a rejected quote shows its reason.
- A model-versus-market summary, rates and dividend inputs with provenance, and a link `C` back from SURF.

### Tab 3 SURF (Vol Surface, [D19a](01-decisions.md#d19a))

**Control row:**
- Axis: Moneyness or Delta (`M`).
- Expiries: Listed Expiries or Tenors (`E`).
- Toggles: Local Vol, Strikes, Match Scales.
- Source, Side (Bid/Mid/Ask) and As-of (live or a stored date, `T`).
- Header values: IV30, IV rank and IV percentile.

**Sub-tabs:**
- **3.1 Vol Table**: tenor by moneyness or delta.
- **3.2 3D Surface**: coloured green to red with a legend, the ATM line highlighted and raw quotes as dots. Drag to rotate (`0` resets). Hover shows a crosshair along the moneyness or delta axis and the expiry axis, with a readout, and links to the Term Structure chart (see [design/README.md](design/README.md#vol-surface-ticker-surf)). The extrapolated region past the last listed expiry is shaded and labelled.
- Linked side charts: vol vs term at the chosen moneyness (default ATM), and the smile at the chosen term (default 3M).
- **3.3 Smile**, **3.4 Term**:
  - Term Structure · ATM panel: Contango or Backwardation, 3M/30D, spread, chart, tenor table.
  - Implied vs realized: IV30, IV90, HV20, IV−HV, IV30/IV90, 1Y history.
- **3.5 Skew**: 25D risk reversal and butterfly history.
- **3.6 Forwards**: per-expiry forward, parity residual, strikes used, implied borrow.
- **3.7 Dividends**: the discrete schedule against the implied dividends, with gap flags.
- **3.8 Prices**: per-contract prices and the early-exercise premium.

**Always-available panels:**
- **Volatility Rich / Cheap · Universe Holdings + Watchlist**: Symbol, IV30, IVR, IVP, Rich/Cheap, 30-90, 25D skew, HV20, IV/HV. A row click opens that name's SURF.
- **Option Calculator · European BS / American CRR**: inputs, then price and Greeks.
- **Options flow**: "not available on free data".

**Key hints:** `C` chain, `P` price, `M` axis, `E` expiries, `0` reset view, `T` stored dates.

### Tab 4 DES, tab 5 FA, tab 6 OWN

- **DES**: profile, identifiers (ticker, CIK, FIGI), exchange, currency, locations ([O5](01-decisions.md#o5)).
- **FA**:
  - statements (income, balance, cash flow) from `reported_facts`, by period;
  - every cell links to the filing and tag;
  - **Ratios and Quality** panel;
  - FINRA short interest and days to cover.
  - A non-US filer shows "No SEC filings — manual input".
- **OWN**: 13F holders with change, and Form 4 insider transactions.

### FX: FX Research

- **EURUSD chart**: 15m candles from the Parquet store, with EMA and SMA overlays. It is ported from `app/static/chart.js` to the chart library.
- **Research Ledger - Walk-Forward Runs**: Stage, Test Block, Brier vs Base, Log Loss vs Base, Result, Date. Read-only, from the ledger file.
- Subtitle: `DUKASCOPY 15M STORE · RESEARCH RULES UNCHANGED`.
- No P&L and no orders ([D11](01-decisions.md#d11)).

### RATES: Rates and Curves

- **UST curve** chart: today, 1W ago and 1Y ago.
- Curve table: Tenor, Yield, Chg bp.
- **Key Rates and Spreads**: Rate, Value, Change, Source. Includes EFFR, SOFR, 2s10s, breakevens, the HY spread and the BoC policy rate.

### WIRP: Rate Probabilities

- Meeting-by-meeting table: Meeting, Implied Rate, P(Cut), P(Hold), P(Hike), with Kalshi and Polymarket side by side.
- A `venue_gap` flag when the venues differ by more than 5 points.
- The Atlanta Fed MPT as a cross-check column.
- **Implied Rate Path** chart.

### PRED: Prediction Markets

- Table: Market, Venue, Yes %, Change, Volume, Closes, Linked To.
- The Linked To code is clickable (`WIRP`, `ECO`, `RATES`, `FX`, `PORT`).
- Subtitle: `KALSHI + POLYMARKET · READ ONLY`.

### Other pages

- **ECO**: any registered series by id, with charts, vintages and source, plus dashboards of grouped series (inflation, labour, growth, energy, Canada).
- **VOLS**: the rich/cheap screener across the universe, with sorting.
- **WL**: watchlist add, remove and tags. Each row links to its security.
- **JOBS: Scheduler and Health.**
  - **Scheduled Jobs** table: Job, Schedule (ET), Last Run, Result, Next.
  - Data-quality counts, feature-flag states, and provider health.
- **GEO**: the GIS map (an embed, or MapLibre over its MVT tiles) inside the chrome, a layer picker, and "GIS unavailable" when the service is down.
- **HELP: Command Codes.** A two-column clickable table (Code, Description), generated from the registry. Planned codes are labelled planned.

## State handling

- **Server state** uses @tanstack/react-query, with keys per API route. Stale times match the job cadence: daily data is cached long, and quotes and jobs are cached short.
- **Client state** (current page, history stack, command line, page-local toggles such as axis and side) lives in a small store. Toggles that change what is shown go in the URL query, so back and forward restore them.
- **Live updates.** Today's `/ws/prices` WebSocket is kept for strip quotes where it exists. Everything else polls.
- **Writes** (trades, watchlist, orders, draft approvals) send the token header when configured, and invalidate the affected queries.

## API contracts

- FastAPI response models are the contract. TypeScript types are generated from the OpenAPI schema, as ERP's `frontend/scripts/gen_api_types.py` generates `schema.gen.ts`. CI fails when the generated file is out of date.
- Numbers come over the wire as decimal strings for money, prices and rates. The UI formats them and does not do arithmetic.
- Every value that can be unavailable is a tagged union: `{status: "ok", value, source, as_of} | {status: "unavailable" | "warming_up" | "stale", reason}`.
- Route groups follow pages: `/api/pf/*`, `/api/trades/*`, `/api/instruments/*`, `/api/val/*`, `/api/options/*`, `/api/surface/*`, `/api/fa/*`, `/api/rates/*`, `/api/econ/*`, `/api/pred/*`, `/api/fx/*`, `/api/geo/*` (proxy through `packages/geo`), `/api/jobs/*`, `/api/alerts/*`, `/api/ai/*`.

## Porting the existing UIs

| Old UI | Ported to | Notes |
|---|---|---|
| Terminal vanilla JS (`frontend/index.html`, `static/*.js`, `cmdbar.js`): market, stock, macro, portfolio, news, dcf/valuation (signals, engine, classic DCF, options iframe), alerts | PORT, security VAL and OPT, ECO and RATES, NEWS, ALRT | Retired once the React pages reach parity (M3 last issue) |
| Options lab (`frontend/static/options/`) and OPM web app (`options_platform/web/app.py`: `/combined`, `/api/surface`, smile and density pages) | OPT, SURF, and the belief/density panel on VAL | The OPM app on `:5002` is retired in M4 ([09](09-migration-plan.md#cutover)) |
| forex-research app (`app/main.py`, `static/chart.js`, `research.html`) | FX | The canvas chart is replaced by the chart library. The forex app on `:8090` is retired in M4 |
| ERP React shell (`frontend/`, React 19, Vite) | Scaffolding reference only: tooling, `gen_api_types.py`, lint and test config | Not imported as a page |
