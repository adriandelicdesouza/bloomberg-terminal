# Project Assessment: Bloomberg Terminal

> **Historical snapshot.** This review describes commit `feaf5ab`, before `backend/vendor/` was removed (#65), before the
> platform (`app/`, `packages/`, `infra/`) existed. Do not use it as the current
> state. For the current state see [../README.md](../README.md), [../infra/README.md](../infra/README.md) and
> [DOC_GAPS.md](DOC_GAPS.md).

- **Scope:** whole repository (`main`, commit `feaf5ab`), including the vendored engines in `backend/vendor/`.
- **Method:** repository and history review, code reading of every backend module and every frontend page, the existing test suite, and independent reproduction of the financial formulas where data or code allowed it.
- **Deliverables:** this report and GitHub issues **#12 to #36** in `adriandelicdesouza/bloomberg-terminal`.
- **Constraints:** no application code, tests, configuration, or data were changed. Nothing was committed or pushed. The pre-existing untracked `backend/data/` was left as found.

Each claim is tagged. **Reproduced** means the behaviour was executed with a scripted check. **Inspected** means read in code only. **Not verified** means I could not check it here.

---

## A. Executive summary

**Overall condition.** The project is an ambitious single-developer prototype with a real valuation engine, but it is not yet a reliable financial terminal. The core DCF arithmetic is correct, and the options pricing math is correct. The defects are concentrated in the places a user would trust most: the trade ledger, portfolio metrics, the per-share value of the classic DCF, and the signal verdicts. Several of these fail silently.

**Most important findings**

1. **Back-dated trades entered without a price are booked at the latest close** (#13, Critical, reproduced). A trade dated 2 October with a close of 110 was recorded at 190, the most recent price. Cost basis and P&L are wrong with no warning.
2. **The classic DCF divides by one share when the share count is missing** (#16, High, inspected and reproduced). Per-share value then equals total equity in dollars.
3. **The two DCF tabs disagree for the same company** (#17, High, inspected). Terminal growth (2.5% vs 2%), cost of debt, beta, risk-free source, and net debt all differ. On identical inputs, changing terminal growth by half a point moves value by 4.4%.
4. **Portfolio metrics are wrong in two places** (#14 and #15, High, reproduced). "Return on Cost" reports 100% where the correct figure is 50%. The signals page weights holdings by cost, so its "Portfolio confluence" headline is not market-weighted.
5. **Verdicts cite backtests that cannot be reproduced** (#21, High, inspected). The UI says "80% band held ~42%". No backtest runs in any application path.

**Biggest threats to reliability.** Silent fallbacks (1 share, the latest price for a past trade, 25% tax for a 0% year, `0%` change for unknown quotes). Caches that store failures for an hour (#31). A single-process server that blocks its own event loop while fetching market data (#30).

**Biggest UX problems.** Navigation mixes four tools under "Valuation" and two DCF calculators sit side by side (#27). Alerts look active but do nothing (#22). The market overview repeats the same quotes twice (#36). The stock page has no statements or ratios (#28).

**Most significant financial calculation risks.** Trade pricing (#13), per-share denominators (#16), inconsistent DCF definitions (#17), the historical FCF tax treatment (#18), the cost-based portfolio weights (#15), and dividend yield silently set to zero in options pricing (#29).

---

## B. Project inventory

### B.1 Architecture and stack

| Layer | Implementation |
|---|---|
| Backend | FastAPI (`backend/main.py`, about 1,470 lines), with routers `engine_api.py`, `options_api.py`, `portfolio_api.py`, `signals_api.py` |
| Financial logic | `portfolio_engine.py`, `portfolio_stats.py`, `signals_engine.py`, and in `main.py` the classic DCF |
| Vendored engines | `backend/vendor/nd_geometry` (polytope DCF, filings, backtest), `erp_engine` (Decimal FCFF engine), `dcf_core`, `options_platform` (BSM, CRR, Greeks, IV) |
| Storage | SQLite `data/terminal.db` (price, macro, and news caches; legacy portfolio and alerts); JSON files for portfolio v2 and signals |
| Frontend | One large `frontend/index.html` (about 1,900 lines, inline script), plus `static/*.js` for the engine, portfolio, signals, and command bar; `static/options/` is a separate app loaded in an iframe |
| Charts | Chart.js (CDN) and Plotly (local `plotly.min.js`) |

**Data sources.** yfinance (quotes, info, balance sheets, options chains), FRED CSV (macro and risk-free rate), SEC EDGAR companyfacts and tickers (filings), Bank of Canada Valet (BoC rate), and Google News and Yahoo RSS (news).

### B.2 Pages

| Nav | Page | Contents |
|---|---|---|
| MKT | Market overview | Ticker bar, cards for S&P 500, NASDAQ, TSX, BTC, main chart, live WebSocket |
| STK | Stock detail | Quote, P/E, market cap, volume, 52-week range, description, 3-month chart |
| MACRO | Macro | 19 cards (18 FRED series and the BoC rate) with sparklines. The fetch makes 20 requests because `CPIAUCSL` and `UNRATE` are each requested twice under two keys |
| PORT | Portfolio v2 | Holdings, trades, dashboard, history vs benchmarks, stats, checks, groups, targets |
| NEWS | News | RSS aggregation, source filter, Google News search |
| VAL | Valuation | Sub-tabs: Confluence signals, Valuation engine, Classic DCF, Options lab (iframe) |
| ALRT | Alerts | Create and delete price alerts (see #22) |

### B.3 Backend endpoints

- **Market and stock (`main.py`):** `/api/market/overview`, `/api/market/history/{t}`, `/api/stock/{t}`, `/api/stock/{t}/history`, `/api/news`, `/api/news/search`, `/api/macro`, `/api/health`, `/api/diagnostics`, `/ws/prices`.
- **Classic DCF (`main.py`):** `GET /api/dcf/{t}` (historicals), `POST /api/dcf/calculate`.
- **Legacy portfolio and alerts (`main.py`):** `/api/portfolio` GET/POST/DELETE, `/api/alerts` GET/POST/DELETE, `/api/alerts/check`.
- **Portfolio v2 (`portfolio_api.py`, prefix `/api/pf`):** `overview`, `trades` (GET/POST/DELETE), `targets`, `groups`, `config`, `history`, `stats`.
- **Signals (`signals_api.py`, prefix `/api/signals`):** `jobs` (POST, GET), `latest`.
- **Valuation engine (`engine_api.py`, prefix `/api/engine`):** `jobs` (POST, GET), `defaults/{t}`.
- **Options (`options_api.py`, prefix `/api/options`):** `quote`, `expiries`, `market`, `price`, `iv`, `surface`.

### B.4 Testing infrastructure

- **Runner:** `pytest` with `pythonpath = .` (`pytest.ini`). Run result: **35 passed** in 36 seconds, with three deprecation warnings (`on_event`, `httpx` in TestClient).
- **Test files:** `test_dcf_historical_periods.py` (synthetic 10-year fixture), `test_filings_quality.py` (quality flags on synthetic filings), `test_engine_api.py` (job lifecycle, JSON cleaning, mesh, audit wiring on synthetic facts), `test_portfolio_engine.py` (ledger totals against the workbook, oversell, average cost, reconciliation).
- **Not present:** frontend tests, tests for most HTTP endpoints, and CI (see F.6 and #33).

### B.5 Existing GitHub issues and PRs

- **Open before this assessment:** #4 (WACC), #5 (tax normalization), #6 (WACC and terminal-growth validation), #7 (valuation diagnostics), #9 (stock lookup 503), #10 (regression tests for stock lookup), #11 (missing SEC data returns 503).
- **Closed:** #1, #2 (period selection), #3 (CAGR direction).
- **PRs:** #8 (CAGR periods), merged.
- **Status of open issues** (inspected, not closed by me):
  - **#6** is largely implemented: `/api/dcf/calculate` refuses WACC at or below terminal growth with HTTP 400. Finite-value validation and range checks remain.
  - **#4** is partly implemented: classic WACC uses market debt weights and is labelled "CAPM with debt weight". Confirm the acceptance criteria before closing.
  - **#5** is partly addressed: WACC clamps the historical tax rate to 0–40%. The FCF history still mistreats 0% and loss years (#18).
  - **#7** is partly implemented: the calculation endpoint returns PV of FCF, PV of terminal value, terminal share, and warnings. The full flag set is not implemented.
  - **#9, #10, #11** remain reproducible by reading the code. I did not reproduce them live, because Yahoo was rate-limiting during this session.

---

## C. UX assessment

### C.1 Navigation and information architecture

1. **Abbreviated, unlabelled navigation.** Seven nav items are labelled MKT, STK, MACRO, PORT, NEWS, VAL, ALRT, with icons and no visible text (`frontend/index.html:675-705`). Users have to learn the codes.
2. **"Valuation" hides four tools** under sub-tabs: Confluence signals, Valuation engine, Classic DCF, and Options lab. The options lab is a separate app in an iframe with its own styling and ticker field (`index.html:843-850`, `static/options/`).
3. **Two DCF calculators** answer the same question with different results (#17). A user can reasonably ask which one to trust, and the UI does not say.
4. **No shared ticker context.** Stock, Classic DCF, and options each have their own ticker input. Moving from a stock to its valuation means retyping.
5. **Duplicate display on the market page.** The ticker bar and the market cards render identical quotes from the same request (`index.html:965` and `:976`) (#36).

### C.2 Interface and workflow

- **Stock lookup** shows price, P/E, market cap, volume, and a description. There are no statements, margins, or standard ratios (#28).
- **Stock detail uses `$` for every ticker.** An `.TO` listing quoted in CAD is shown with `$` (`index.html:1068`) (#24).
- **Classic DCF** shows a 10-year historicals table, assumptions with auto-fill (average, 3-year, median, CAGR), a FCF chart, and a sensitivity heatmap. The layout is dense but readable. The table has no currency or units beyond the `$M` labels. Its FCF row is wrong for 0% and loss years (#18).
- **Portfolio v2** has the most complete workflow (ledger, holdings, dashboard, history, stats, checks). It has the most serious correctness problems (#13, #14), and the trade form invites exactly the error in #13 by letting users leave the price blank.
- **Alerts** list shows "● ACTIVE" for every alert, and "Check" says "see alerts.log on server" (#22).
- **Loading, error, and empty states** are handled in most sections. Several `fetch` calls ignore HTTP errors (`addAlert`, `deleteAlert`, `addHolding`, `deleteHolding`).

### C.3 Duplicate and dead functionality

- Two portfolio systems on the backend (legacy `/api/portfolio` in `main.py`, and v2 at `/api/pf`), plus dead legacy UI (`_legacyLoadPortfolio`, `addHolding`, `deleteHolding`) (#32).
- Two `runDCF` definitions in `index.html` (`:1592` and `:1862`). The second wins (#32).
- Confluence scoring in Python (`signals_engine.confluence`) and again in JavaScript (`static/signals.js` `score()`). The UI shows the JavaScript result (#12).
- Two DCF calculators (#17).

### C.4 Recommendations

1. Restructure navigation around tasks (look up, value, portfolio, monitor), with visible labels and a shared ticker (#27).
2. Give the classic DCF and the valuation engine one defaults set, and either merge them or label one as legacy (#17, #12).
3. Remove duplicate displays from the market page (#36).
4. Add statements and standard ratios to the stock page (#28).
5. Make alerts real, or hide them until they are (#22).

---

## D. Financial accuracy assessment

### D.1 Calculations inspected

- **Classic DCF:** historicals (`fetch_dcf_historicals`), revenue CAGR and growth windows, the historical FCF row, WACC defaults, net debt, and the projection and valuation endpoint (`/api/dcf/calculate`).
- **Vendored DCF:** `backend/vendor/nd_geometry/dcf.py` (projection, mid-year discounting, terminal value, WACC build).
- **Options:** `options_platform/pricing/bsm.py`, `binomial.py`, `implied_vol.py`, `greeks.py`; the options API.
- **Portfolio:** `portfolio_engine.py` (ledger, average cost, holdings, summary, checks), `portfolio_api.py` (pricing, history, stats), `portfolio_stats.py` (performance ratios, beta, risk decomposition).
- **Signals:** `signals_engine.py` (regression, LOO residuals, price signals, confluence) and `signals_api.py` (weights and the DCF z-score).

### D.2 Confirmed defects (reproduced)

| # | Defect | Reproduction | Impact | Issue |
|---|---|---|---|---|
| 1 | Back-dated trade without a price takes the latest close | Trade date close 110, latest 190; recorded at 190 | Wrong cost basis and P&L, silently | #13 |
| 2 | Return on cost mixes realized gains with open cost | Gain 100, capital put to work 200, reports 100% (correct 50%) | Overstated metric | #14 |
| 3 | Signals weights use cost basis | Market weight 0.75, cost weight 0.50 | "Portfolio confluence" not market-weighted | #15 |
| 4 | Missing share count becomes 1 share | `shares: 1` returned | Per-share value equals equity in dollars | #16 |
| 5 | Historical FCF applies 25% to a 0% tax year | 0% tax, FCF 585 (correct 810, -28%) | Misstated historical FCF | #18 |
| 6 | Loss years receive a tax credit in historical FCF | EBIT -500, FCF -495 (endpoint gives -500) | Inconsistent with the calculation endpoint | #18 |
| 7 | Sensitivity centre differs from headline | WACC 9.37%: headline 25.73, centre 25.61 | Misleading grid | #19 |
| 8 | CAGR wrong with trailing missing years (latent) | `[100,121,None]` gives 10%, correct 21% | Latent only | #20 |
| 9 | "Older 5-year" window has four observations, and the test enshrines it | Test asserts the four-value average | Display only; false test | #20 |
| 10 | Dividend yield defaults to zero | Call 10.45 at q=0, 8.65 at q=3% | Options prices biased for dividend payers | #29 |
| 11 | Two DCF definitions for the same company | TGR 2.0% vs 2.5%: 27.88 vs 29.12 | Conflicting values across tabs | #17 |

### D.3 Independently verified calculations (matched references)

- **DCF endpoint arithmetic.** Projection, NOPAT with no credit on losses, D&A and capex, end-of-period discounting, terminal value, and equity bridge. My independent recomputation matches to two decimals (25.73). The 400 path for invalid types also works.
- **Black-Scholes-Merton.** Call and put (10.4506 and 5.5735), with dividend yield (8.6525 and 6.7309, checked against an independent implementation). Greeks match textbook values: delta 0.6368, gamma 0.01876, vega 37.52, rho 53.23, theta -6.414 per year. Put-call parity holds exactly.
- **Implied volatility.** Round trip recovers 0.25 exactly.
- **CRR binomial.** European exercise converges to BSM (5.571 at 800 steps against 5.5735). The American default prices above European, as expected.
- **Portfolio ledger.** Average-cost realized P&L and reconciliation identities hold, and the existing tests match the workbook totals.
- **Portfolio beta and OLS.** Beta equals the OLS slope (0.98635).
- **Vendored DCF conventions.** Mid-year discounting and terminal-value timing match the module's stated convention. Tax applies only to positive EBIT.
- **Engine README.** Blume adjustment (0.67b + 0.33, clamped 0.5-2.0), `^TNX` risk-free rate, cost of debt rf + 1.5%, terminal growth 2% (1-3%), ERP 4.25% (3.75-5.5%) all match the code.
- **Momentum 12-1 and LOO residuals.** Index conventions and the leave-one-out residual formula are correct.

### D.4 Potential risks (not confirmed as defects)

- **Terminal FCF is not normalized.** The terminal year uses the fade-year reinvestment and working-capital drag, not the terminal growth rate. Reinvestment is therefore likely overstated, which is conservative. The effect has not been quantified. ROADMAP item 4 already acknowledges the working-capital gap.
- **Hand-set constants** in the valuation (ERP 4.25%, cost-of-debt spread, terminal growth) and in signals (weights, thresholds, clip, scaling) (#21).
- **Silent fallbacks.** Risk-free 4.5% when FRED fails (classic DCF), beta defaulting to 1.0 when yfinance returns none (`main.py:925`), `tv_share = 1.0` and exit multiple `0` when enterprise value is negative (`dcf_value`, polytope). These keep the pipeline running but hide nonsense.
- **Net debt includes long-term investments** in the classic DCF (`Investments And Advances`). Equity-method stakes are not cash. Impact depends on the company (#17).
- **Stale price in the DCF cache.** The DCF result, including current price and market cap, is cached for an hour (#31).
- **Unit ambiguity.** The portfolio "Own/B" column is `shares / outstanding x 1e9`, which is not a standard unit and is not labelled.
- **alpha_t standard error.** It uses residual standard deviation over root-n rather than the intercept's standard error. I checked numerically on daily data: the difference is negligible (t = -0.1533 against -0.1532 from OLS), so I did not raise an issue.

### D.5 Missing validation

- No backtest of the signal verdicts is wired into the application (#21).
- No test compares classic DCF output with the valuation engine on the same inputs (#17).
- The engine audit (`_audit`) reports gaps but never fails a run.
- Live verification of the valuation engine on a real filer was **not possible in this session** (see G).

---

## E. Functional completeness

| Feature | Status | Notes |
|---|---|---|
| Market overview | Complete, with defects | Duplicate display, TSX label, silent 0% change (#36) |
| Live prices (WebSocket) | Complete, with a performance defect | Blocks the event loop (#30) |
| Stock detail | Partial | No statements or ratios (#28); `$` for all currencies (#24) |
| Macro | Complete, with a performance defect | Sequential fetch; failures cached (#31) |
| News feed and search | Complete | Unescaped rendering (#26) |
| Portfolio v2 (ledger, holdings, dashboard, history, checks) | Complete, with correctness defects | #13, #14, #15, currency (#24) |
| Portfolio stats | Implemented, untested | No tests (#33) |
| Classic DCF | Implemented, with defects | Shares fallback (#16), FCF tax (#18), sensitivity centre (#19), defaults (#17) |
| Valuation engine | Implemented; live check not possible here | Three DCF cross-checks; the audit reports but does not enforce (#12) |
| Confluence signals | Implemented, unvalidated | Verdicts rest on uncommitted backtest claims (#21); duplicate scoring (#12) |
| Options lab | Implemented | Dividend yield defaults to 0 (#29) |
| Alerts | **Not functional** | #22 |
| Legacy portfolio | Dead UI; live endpoints | #32 |
| Canadian listings in DCF and engine | **Not functional** | #23 |
| Financial statements and ratios | **Missing** | #28 |

**Duplicated features:** two DCF calculators, two portfolio backends, two scoring implementations, duplicate market-page display, duplicate `runDCF`.

---

## F. Technical assessment

### F.1 Architecture

- **Boundaries are blurred.** Data acquisition, normalization, calculation, and presentation are mixed in `main.py` (the classic DCF historicals function alone is about 360 lines of fetch, normalization, and metric code). The frontend recomputes signal scores (#12).
- **Four DCF implementations** exist (classic, polytope, `erp_engine`, `dcf_core`), and only the engine uses the vendored three. The engine audit shows the gap; it does not reconcile (#12, #17).
- **Vendored packages** (`backend/vendor/`, about 1 MB) are used as libraries but cannot be updated independently of this repository.

### F.2 Code quality

- Long functions and magic numbers (for example `fetch_dcf_historicals`, `dcf_calculate`, the signals scorer).
- Dead code and duplicate definitions (#32).
- Inline HTML and JavaScript in one 1,900-line file.
- Inconsistent error handling (see F.4).

### F.3 Data integrity

- Caches store failures as successes (#31).
- Currency is not part of the trade model (#24).
- Share and debt sources differ between the two DCFs (#17).
- SEC lookup does not handle exchange suffixes (#23).

### F.4 Security

- **No authentication on state-changing endpoints**, and the server binds to `0.0.0.0` (#25). The ROADMAP says Cloudflare Access fronts the tunnel, but nothing in the application enforces that.
- **Unsafe innerHTML sinks** for news and stock metadata (#26). The page has no Content-Security-Policy.
- **Error text returned to clients** and an HTML catch-all that returns 200 for unknown `/api` paths (#34).
- **Personal contact address hard-coded** as the default SEC User-Agent (#34). The repository is private.
- **SQL.** Queries use parameters. Table names in `cache_get` and `cache_set` come from constants. I found no injection path.

### F.5 Performance

- The WebSocket broadcast blocks the event loop (#30).
- The macro fetch is sequential with retries. Worst case is about 11 minutes when requests time out, and it requests two series twice (#31).
- Signals fetch `info` for each ticker through a thread pool of eight, with a 12-hour cache per name.
- Portfolio market cache is a single slot. Calls with different start dates evict each other (low impact).

### F.6 Testing

- **35 tests pass**, but they guard a narrow slice (see B.4).
- **Tests that enshrine a defect:** the older-window assertion (#20).
- **Gaps that matter most:** `POST /api/dcf/calculate`, portfolio pricing and writes (the #13 defect is untested), portfolio stats, signals engine, options pricing (verified here but not in the suite), macro, news, alerts, and all frontend code (#33).
- **No CI.** The suite runs only when someone runs it locally.

### F.7 Repository hygiene

- `backend/data/` is untracked and holds a 0-byte database and a cache. `.gitignore` covers only root-level `data/*.db` (#35).
- The vendored caches default to a path relative to the working directory (`company.py:69`) (#35).
- ROADMAP item 1 refers to a backup file that is not in the repository (#35).

---

## G. Prioritized findings

Severity follows the rubric in the assessment request. Within a severity, the order reflects practical importance: how often a user hits the path, and how silent the failure is.

| Rank | Issue | Severity | Category | One-line reason |
|---|---|---|---|---|
| 1 | #13 | Critical | Financial Accuracy | Trades without a price silently take the latest close |
| 2 | #16 | High | Financial Accuracy | Missing share count becomes 1 share in the classic DCF |
| 3 | #17 | High | Financial Accuracy | Two DCF tabs disagree for the same company |
| 4 | #14 | High | Financial Accuracy | Return on cost overstated 2x in the reproduced case |
| 5 | #15 | High | Financial Accuracy | Signals headline uses cost weights |
| 6 | #21 | High | Testing | Verdicts cite a backtest the repo cannot reproduce |
| 7 | #22 | High | Functionality | Alerts show "active" and never notify |
| 8 | #23 | High | Data Integrity | Canadian listings fail in the DCF despite the example |
| 9 | #25 | High | Security | Mutating endpoints are unauthenticated and listen on all interfaces |
| 10 | #12 | High | Architecture | Financial logic duplicated across Python, JavaScript, and four DCF engines |
| 11 | #18 | Medium | Financial Accuracy | Historical FCF misstates 0% and loss years |
| 12 | #29 | Medium | Financial Accuracy | Dividend yield silently 0 in options |
| 13 | #24 | Medium | Data Integrity | Currency labels and trade currency inconsistent |
| 14 | #26 | Medium | Security | Unescaped external text in innerHTML |
| 15 | #27 | Medium | UX | Navigation mixes tools and hides two DCFs |
| 16 | #28 | Medium | Functionality | No statements or standard ratios |
| 17 | #30 | Medium | Performance | Event loop blocked every five seconds |
| 18 | #31 | Medium | Performance | Sequential macro fetch; failures cached |
| 19 | #32 | Medium | Architecture | Legacy writable endpoints and dead UI |
| 20 | #33 | Medium | Testing | Key paths untested; one test enshrines a defect |
| 21 | #19 | Low | Financial Accuracy | Sensitivity centre differs from headline |
| 22 | #20 | Low | Financial Accuracy | Older window and CAGR with trailing gaps |
| 23 | #34 | Low | Security | Error text, HTML 200 for API routes, hard-coded address |
| 24 | #35 | Low | Architecture | Stray files, cwd-relative caches, stale docs |
| 25 | #36 | Low | UX | Duplicate quotes, TSX label, silent 0% |

---

## H. GitHub issues

| # | Title | Severity | Category | URL |
|---|---|---|---|---|
| 12 | Financial calculations are implemented in several places with different conventions (parent) | High | Architecture | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/12 |
| 13 | Trades entered without a fill price are priced at the latest close, not the trade-date close | Critical | Financial Accuracy | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/13 |
| 14 | Portfolio "Return on Cost" divides total gain, including realized P&L, by open-position cost only | High | Financial Accuracy | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/14 |
| 15 | Signals page weights holdings at cost, so "Held" weights and "Portfolio confluence" are not market-weighted | High | Financial Accuracy | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/15 |
| 16 | Classic DCF uses 1 share when the share count is missing, which inflates per-share values | High | Financial Accuracy | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/16 |
| 17 | Classic DCF and Valuation Engine use different defaults and definitions for the same inputs | High | Financial Accuracy | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/17 |
| 18 | Classic historical FCF taxes 0%-tax years at 25% and credits tax benefits on loss years | Medium | Financial Accuracy | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/18 |
| 19 | DCF sensitivity grid centre does not match the headline value | Low | Financial Accuracy | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/19 |
| 20 | Historical growth statistics: "older 5-year" window and CAGR with trailing gaps | Low | Financial Accuracy | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/20 |
| 21 | Signal verdicts and the 2.5x DCF band cite backtests this repository cannot reproduce | High | Testing | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/21 |
| 22 | Alerts are not functional | High | Functionality | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/22 |
| 23 | Canadian listings (.TO) cannot use the classic DCF or valuation engine | High | Data Integrity | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/23 |
| 24 | Currency labelled inconsistently; trades carry no currency | Medium | Data Integrity | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/24 |
| 25 | State-changing endpoints have no authentication; server listens on all interfaces | High | Security | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/25 |
| 26 | News and stock-detail text inserted into innerHTML without escaping | Medium | Security | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/26 |
| 27 | Navigation: Valuation page mixes four tools; two DCF calculators side by side | Medium | UX | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/27 |
| 28 | Stock detail and DCF show no statements or standard ratios | Medium | Functionality | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/28 |
| 29 | Options: dividend yield defaults to 0 and is never sourced | Medium | Financial Accuracy | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/29 |
| 30 | WebSocket broadcast calls blocking `market_overview()` on the event loop | Medium | Performance | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/30 |
| 31 | Macro: sequential FRED fetch; all-failed results cached for an hour | Medium | Performance | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/31 |
| 32 | Legacy `/api/portfolio` endpoints remain live and writable; dead UI code | Medium | Architecture | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/32 |
| 33 | Test suite gives false confidence | Medium | Testing | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/33 |
| 34 | Security hygiene: error text, HTML 200 for API routes, hard-coded contact address | Low | Security | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/34 |
| 35 | Repository hygiene and documentation drift | Low | Architecture | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/35 |
| 36 | Market overview: duplicate quotes, TSX label, unknown change shown as 0% | Low | UX | https://github.com/adriandelicdesouza/bloomberg-terminal/issues/36 |

**Existing issues to re-check:** #4 and #6 look largely implemented, #5 and #7 partly, and #9, #10, #11 remain reproducible by reading the code. I did not comment on or close any existing issue.

**Labels.** I used only the repository's existing labels: `bug` for defects, `enhancement` for missing features and test gaps, and `documentation` for drift. I did not create a category taxonomy.

---

## I. Recommended development roadmap

Each phase depends on the earlier ones only where noted. Items marked **owner approval** need your confirmation before any change.

### Phase 0: stop silent financial errors (small, high value)

1. **#13** Price back-dated trades on their trade date. Add a regression test. **Owner approval** before correcting any existing trade records.
2. **#16** Remove the one-share default. Show an explicit state.
3. **#14** Define return on cost explicitly, and fix the reconciliation check with it.
4. **#15** Weight the signals page with market value.
5. **#25** Decide on network exposure and an authentication approach. **Owner approval** required.

### Phase 1: one set of financial definitions

6. **#12** (parent) Choose one DCF kernel per use, share defaults, and move confluence scoring to the server.
7. **#17** Align the classic DCF and the engine on terminal growth, cost of debt, beta, risk-free source, and net debt, or show the differences on screen.
8. **#18** Fix the historical FCF tax treatment, consistent with the calculation endpoint. Depends on the tax work in #5.
9. **#29** Source dividend yield and label assumed values.
10. **#19**, **#20** Small DCF correctness fixes with tests.
11. **#21** Commit a reproducible backtest, or remove the numerical claims and label the verdicts as heuristic.

### Phase 2: functional defects

12. **#22** Make alerts real: evaluated state, shown in the UI.
13. **#23** Support Canadian listings through a documented mapping, or state clearly that they are unsupported.
14. **#24** Store currency per trade. Owner confirms the seed fills first.
15. **#26** Escape external text and restrict link schemes.
16. **#31** Parallel, bounded macro fetch; do not cache total failures.
17. **#30** Move blocking calls off the event loop.
18. **#32** Remove legacy endpoints and dead code, after the owner confirms the data migration.

### Phase 3: tests and tooling

19. **#33** Regression tests for each verified-correct formula and each confirmed defect. Add CI.

### Phase 4: UX and features

20. **#27** Navigation restructure with a shared ticker.
21. **#28** Statements and standard ratios with unit tests.
22. **#36** Market overview clean-up.
23. **#34**, **#35** Security and repository hygiene.

---

## J. Limitations of this assessment

- **Live valuation engine not verified.** The SEC requires a contact in the User-Agent. I did not send the owner's contact details on my own initiative, so I could not run the engine's three-way audit on a real company. The repository's own tests cover the wiring on synthetic filings. A live run would test the three-way agreement on actual data. If you give me a contact string for `ND_SEC_USER_AGENT`, I can run the audit on a real company and add the results to this report.
- **Live market data partly unavailable.** Yahoo was rate-limiting during the session, so quote and balance-sheet checks are by reading, not by live data.
- **Frontend not run in a browser.** The JavaScript was read, not executed. The XSS findings (#26) are about unsafe sinks, not demonstrated exploits.
- **WebSocket lag not measured** (#30).
- **Signal predictive power not tested.** I checked the arithmetic, not whether the verdicts predict anything.

---

## Appendix: reproduction notes

Reproductions were run as throwaway scripts outside the repository, with network and storage patched where needed (`fastapi.testclient`, monkeypatched market data and `save`). The scripts did not modify `data/`, `backend/data/`, or any tracked file. Commands used the project's `.venv`.
