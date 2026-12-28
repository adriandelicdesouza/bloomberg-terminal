# 04 Engines and analytics

## One valuation path: `erp_engine`

`erp_engine` is the only authoritative valuation engine ([D8](01-decisions.md#d8)). Today it lives in ERP at `engine/src/erp_engine`, and an identical copy is vendored in `backend/vendor/erp_engine`.

What it is:
- **Pure Python with no third-party dependencies** (ERP D36). Frozen dataclasses hold inputs and outputs.
- **Decimal arithmetic**: precision 34, `ROUND_HALF_EVEN`, with invalid, division-by-zero and overflow trapped (`core/numbers.py`).
- **Versioned.** `version.py` holds `ENGINE_VERSION = "0.1.0"` plus a `MODULE_VERSIONS` map of nine modules.
- **Golden tests.** `engine/tests/test_engine_golden.py` checks against `golden/outputs.json`, which stores the input hash, output hash and per-share value for benchmarks B1, B1-VD, B2 and B3. Golden values are regenerated only with `ERP_UPDATE_GOLDEN=1`.
- **Independent reference** (ERP D26). `tests/reference/*.py` uses `Fraction` and `mpmath` and is forbidden to import `erp_engine` or `decimal`.

It becomes `packages/engine` unchanged, apart from packaging. Every valuation in the platform goes through it:

| Caller today | Change |
|---|---|
| Classic DCF in `backend/main.py` (`dcf_compute`, `fetch_dcf_historicals`, `/api/dcf/*`; float, end-of-period, Gordon terminal value) | Rebuilt as an adapter that maps the page's inputs into engine inputs. Includes the working-capital terminal-year fix ([C9](01-decisions.md#corrections-from-the-code)): the terminal FCF must not carry year N's working-capital change forever. **Done (#62):** `backend/dcf_adapter.py`; engine terminal form `simple_steady_nwc` (terminal FCF = pre-WC FCF_N·(1+g) − NWC_N·g), engine 0.2.0. WACC still comes from `valuation_defaults.wacc` |
| `nd_geometry/dcf.py` `dcf_value` / `company_model` (mid-year, float, one call per draw) | Replaced by a `Valuator` call into the engine. See below |
| `backend/engine_api.py` (imports `nd_geometry.dcf` directly) | Calls the engine and geometry through their package APIs |
| Signals DCF family (`signals_engine.score_row`) | Reads stored `val.runs` and `val.belief_runs`. It never computes a DCF itself |
| OPM `combined.py` | Ported into the options and geometry packages and calls the engine |

Every run is stored in `val.runs`, with the engine version, input hash and each input's source and timestamp ([03](03-data-model.md#val-and-sig-valuations-and-signals)).

## `nd_geometry` calls the engine

`packages/geometry` keeps belief distributions, the Gaussian copula, polytopes, support and hull, the reverse DCF and the combined view. It no longer owns a DCF.

- **Interface.** It defines `Valuator.value(inputs) -> Decimal`. `company_model` and `backtest` evaluate draws through it. The default implementation calls `erp_engine`.
- **Conventions.** Geometry today discounts mid-year; the engine supports `Convention.MID_PERIOD`. The mapping is explicit and tested so that the belief median matches a direct engine run on the median inputs.
- **Performance.** A belief run evaluates thousands of draws. The M1 issue benchmarks the Decimal engine per draw. If it is too slow, see [O12](01-decisions.md#o12). There is no silent float DCF in geometry.
- **Reconciliation.** There are three copies today ([C3, C4](01-decisions.md#corrections-from-the-code)):
  - OPM's copy is the base;
  - then phase-29's `input_overrides`;
  - then the terminal-only fixes: Damodaran ERP range in `dcf.py`; SBC, second CASH tag, `STALE_DAYS`, `GAP_CLIP`, median ranges and quality flags in `filings.py`; market shares and debt in `company.py`.

  See [09](09-migration-plan.md#reconciling-nd_geometry).
- **Open calibration issues** carried from OPM: #41 (direction count and hull-volume stability) and #51 (belief bands cover 65% held-out against an 80% target).

## `dcf_core` as test oracle

- `dcf-core` main v0.2.0 (float; end-of-period default; optional mid-year; WACC and sensitivity) becomes `packages/dcf-oracle`. Only tests use it.
- The terminal's vendored copy is v2, which is older, and is dropped.
- **Cross-check gate:** `tests/oracle/test_engine_vs_dcf_core.py` runs a shared set of end-of-period cases (no stub period, no mid-year, Gordon terminal value, plain FCFF) through both.
  - The tolerance is a relative difference ≤ 1e-6 on enterprise value and per-share value. That is float precision versus Decimal on identical formulas.
  - Any case the two models define differently (for example tax on losses, or opening-year working capital in dcf-core v2) is excluded with a written reason, not loosened.
- The oracle never feeds a number to the UI.

## Engine audit, reframed

Today `_audit()` compares `polytope_model` (the baseline) with `erp_engine` and `dcf_core` ([C11](01-decisions.md#corrections-from-the-code)). The new AUDIT panel on the VAL tab treats the engine as the baseline:

| Row | Meaning | Threshold |
|---|---|---|
| Engine | `erp_engine` per-share value (authoritative) | none |
| Oracle | `dcf_core` on the same inputs, under its end-of-period convention, shown only when the case is comparable | relative gap ≤ 2% after aligning the convention, otherwise flag |
| Belief median | geometry median of draws through the same engine | inside the belief band; flagged when the engine value is outside the 10–90% band |
| Prior run | the last stored `val.runs` value | change flagged above 10% with no new filing |

Implemented in `backend/engine_api.py` (`_audit`, `audit_checks`). The engine row runs with its full trace (`trace=True`), so the audit keeps the input and output hashes. The oracle is priced with mid-year discounting to match the engine's convention. Rows with no comparable data show `unavailable` and do not fail the audit. The prior run needs stored `val.runs`, so it stays `unavailable` until persistence lands (M2). The audit records results in `val.audit` once that lands.

## Options

- **One package** (`packages/options`, from OPM main, which is ahead of the vendored snapshot):
  - `pricing/bsm.py`;
  - `pricing/binomial.py`: CRR with 1001 steps by default, 2001 reference steps, and Leisen-Reimer available;
  - `pricing/implied_vol.py`: brentq, `MIN_VEGA = 1e-4`, `MAX_RESIDUAL = 1e-8`;
  - `pricing/greeks.py`;
  - `analytics/*`, `strategies/*`;
  - `data/quotes.py`.
- **One IV solver.** `analytics/vol_diagnostic.py` (its own BSM and IV) and the vendored `option_combine` bisection solver are switched to `pricing.implied_vol.solve_implied_vol`.
- **Inputs through `data`.** Rates and dividends stop being flat (^IRX, trailing q). Rates come from the curve layer and dividends from the discrete schedule (D19a.4). The flat versions remain only as a labelled fallback when the curve is unavailable.

### Quote-acceptance rule

One function, `options.data.quotes.checked_mid`, decides whether a quote is usable. It rejects a quote when:

- the bid or ask is missing or zero;
- the market is crossed;
- the relative spread is above `MAX_RELATIVE_SPREAD` = 0.25 ([D34](01-decisions.md#d34), was O11);
- the mid is below its lower bound: undiscounted intrinsic value for American exercise (the default), or the discounted European bound when `exercise="european"` is passed.

The METHODOLOGY section 2 limit of 50% in `legacy/options-pricing-model/docs/METHODOLOGY.md` is superseded by D34 (0.25). That legacy copy is not edited.

Surface building also applies `MIN_MID_PRICE = 0.05`, the moneyness band (0.6–1.6) and the IV range (0.02–2.0). Every caller uses this function, with the one constant. `vol_diagnostic` passes `exercise="european"` by default because its chain is BSM-priced.

### Option marks

`OptionMarker.mark(contract, date)` returns a value and a method ([D10](01-decisions.md#d10)):

1. **`quote`**: the accepted mid from the day's chain snapshot.
2. **`model_crr` or `model_bsm`**, when the quote fails. American equity options use CRR with discrete dividends; European ones use BSM. The vol comes from the fitted surface at the contract's moneyness and expiry when a surface exists (D19a.1 purpose 2), and otherwise from the last accepted IV, marked stale with its age.
3. **`manual`**: Adrian's override, always labelled.

The mark, method, rejection reason and inputs hash are stored in `market.marks`.

## Volatility surface pipeline ([D19a](01-decisions.md#d19a))

For each underlying and as-of time:

1. **Chain.** Load the stored snapshot and apply the quote-acceptance rule.
2. **Rates.** Interpolate the Treasury zero curve to each expiry's exact year fraction (ACT/365). Record the curve date.
3. **Dividends.** Build a discrete projected schedule from history and announced dividends (ex-date, amount, source). A projected amount is labelled `projected`.
4. **Forward per expiry.** Use put-call parity on near-ATM strike pairs with a robust (Huber or trimmed) fit across strikes. Store the forward, the strikes used and the residual. Report the implied dividend and implied borrow (carry left after rates and dividends), and flag a gap above a threshold.
5. **De-Americanise.** For each accepted contract, solve a CRR tree with the discrete dividends to get the American IV. Then price the European equivalent at that IV, and store the early-exercise premium.
6. **Fit** in log-forward-moneyness `k = ln(K/F)` against `T`:
   - SVI per expiry with no-butterfly constraints, then calendar checks across expiries (SSVI as the alternative).
   - Store the parameters and the pass or fail result of each check.
   - A fit that fails falls back to the existing raw interpolation view (OPM `griddata` and `vol_diagnostic`), labelled `raw_interp`. Local vol is disabled in that case.
7. **Derive:**
   - the grid ([D19a.5](01-decisions.md#d19a5)) and metrics ([D19a.6](01-decisions.md#d19a6));
   - Dupire local vol, only from an arbitrage-free fit;
   - the price density per expiry from the fitted surface, which replaces OPM's quadratic-smile density once validated (OPM decision #46).
8. **Extrapolation.** Beyond the last listed expiry, up to 10Y, values are flat in total variance. They are flagged `extrapolated` in every API response so the UI can shade them.

IV rank and percentile need 252 stored days and return `warming_up` until then. Every input exposes source and timestamp to the page.

## Bonds ([D9](01-decisions.md#d9))

`BondPricer.price(bond, date)` returns clean and dirty price, accrued interest, yield to maturity, modified duration, convexity and DV01.

- The discount rate is the Treasury par curve, bootstrapped to zero rates and interpolated to each cash-flow date, plus a credit spread.
- The spread input exists in `bond_terms`. It is ignored, and shown as "spread off", while `BOND_CREDIT_SPREAD_ENABLED=0`.
- Day count and frequency come from `bond_terms`.
- A manual price overrides the model and is labelled `manual`.

## Portfolio analytics

All of this lives in `packages/portfolio`, and all arithmetic uses Decimal.

- **Ledger.** Realized P&L and cost basis use **average cost**, the Canadian adjusted cost base ([D31](01-decisions.md#d31)). FIFO is not used. Lots stay one row per opening trade, with closures allocated pro rata by remaining quantity. Shorts keep a net-proceeds pool. Splits scale quantities and keep pool cost. Option expiry realises at zero. Assignment or exercise moves the premium into the underlying leg at the strike. Corrections are reversing trades (`corrects_id`), and replay skips both rows. Realized P&L is in native currency and USD.
  - USD cost uses the FX rate on the trade date (from `fx_daily`, or a rate entered with the trade).
  - Realized USD P&L uses the close-date rate.
  - Average-cost view per position: cost basis and average cost per unit, native and USD.
- **Valuation.** Each position is marked by its kind:
  - equities and ETFs: the daily close;
  - options: `OptionMarker`;
  - bonds: `BondPricer`;
  - FX pairs: `fx_daily`;
  - cash: face value.
- **USD totals.** Native market value × FX to USD. FX P&L (currency effect) is reported separately from local P&L.
- **Reconciliation identity** (the CI gate). For any trade set and date:
  - Σ realized + Σ unrealized + Σ income (dividends, coupons, interest) − Σ fees = NAV(end) − NAV(start) − net external cash flows.
  - This holds in each native currency and in USD after conversion.
- **Exposure:** by asset class, currency, sector, group and underlying, with option delta-adjusted exposure.
- **Risk:** today's `portfolio_stats.py` metrics are kept: Sharpe-style ratios, benchmark regression, tail risk and covariance risk breakdown. The risk-free rate comes from the curve layer instead of ^IRX. Scenarios (spot and vol shocks through the surface) come after surface purpose 5.
- **Hooks** ([D2](01-decisions.md#d2)): each holding row links the engine fair-value gap, signal verdict, IV rank and rich/cheap, TP and SL distance, and the GIS context once the research issue approves it.

## Portfolio optimizer (proposed, not approved)

Status: proposed on 2026-12-18 from the spec grilling in the Finance Platform project. Adrian chose option B (optimizer over holdings and watchlist). This section needs an approved decision entry before any issue depends on it.

- **Scope:** a read-only tool, run on request only. It scores the holdings and watchlist, then proposes target weights that raise Sharpe under constraints. It books no trade, sends no order and changes no holding (D22, D52).
- **Expected returns:** historical mean, shrunk toward zero, with optional user views stored with a date and label. Every value is labelled as an estimate. Upside to the `erp_engine` fair value is a later input, not part of v1.
- **Covariance:** sample covariance over a fixed one-year window, with shrinkage implemented in Decimal, so no new dependency is added. Any library needs an O15 entry first.
- **Constraints:** long only, maximum weight per name (default 20%), options at delta-adjusted exposure and flagged. Turnover and sector caps are optional.
- **Method:** a QP for mean-variance, with the Sharpe ratio found by a search over the risk-aversion path. An LP variant (mean absolute deviation risk) is a later option.
- **Validation:** pre-registered pass bar and a holdout window, fixed before the run (the same discipline as D11), so the optimizer cannot pick weights that only fit its own history.
- **Placement:** a read-only view on the portfolio page, command code `RBAL` (rebalance; chosen by the spec author on Adrian's instruction, 2026-12-18; changeable in the code table). Output is a table of current weight, proposed weight and estimated Sharpe change, with its inputs and vintage.
- **Engine:** the optimizer is Python (Decimal) and lives in `packages/portfolio`, reusing `statistics.py`. It does not add a DCF or touch `erp_engine`.
- **AI narrative:** off. It needs explicit approval and would only draft text (D22).

Decided by Adrian (2026-12-18): expected returns C (blend of history and user views, labelled); covariance shrinkage B (hand-written in Decimal); risk measure A (variance, QP); command code `RBAL` (changeable); watchlist data from the existing free adapters only; regime features A (VIX, term slope, HY spread, dollar index, equity trend); three regimes; clustering approved first, HMM approved; commission not defaulted; full-rebuild view as a separate header; pass-bar margin 0.1 Sharpe over each benchmark.

### Development and function plan (proposed)

**Functions (all in `packages/portfolio`, Decimal, no I/O):**

1. `estimate_returns(history, views) -> ExpectedReturns`: historical mean shrunk toward zero; user views override when present. Each value carries its source and as-of date.
2. `estimate_covariance(returns, window) -> Covariance`: sample covariance with shrinkage, in Decimal.
3. `optimise_weights(mu, cov, constraints) -> Proposal`: QP for the mean-variance path; returns the weights with the highest Sharpe that satisfy the constraints.
4. `what_if(position, delta) -> SharpeDelta`: Sharpe change for one trim, add or exit (reuses `statistics.py`).
5. `validate(proposal, holdout) -> PassReport`: runs the pre-registered pass bar on a holdout window; the result is recorded as pass or fail, never tuned after the fact.

**Inputs:** holdings and NAV history from the portfolio, the watchlist, daily prices from the existing free-data adapters, the risk-free rate from the curve layer.

**Outputs:** a proposal table (current weight, proposed weight, estimated Sharpe change, inputs and vintage) and a validation result. Nothing is booked.

**Milestones (one PR per issue, per the issue workflow):**

- M-opt-1: spec approval, plus the O15 check for any new library. Blocked until Adrian approves the open items above.
- M-opt-2: the `estimate_*` functions and their tests, using fixed fixtures with known answers.
- M-opt-3: `optimise_weights` and `what_if`, with tests for the constraints and the Sharpe maximum on small known cases.
- M-opt-4: `validate` with a holdout window and the pass bar, recorded before the first run.
- M-opt-5: the read-only view on the portfolio page under the chosen command code, plus a dashboard test.

Each milestone is a separate issue, and none starts until the one before it is merged.

**Build status (2026-12-18):** M-opt-2 to M-opt-4 are in `packages/portfolio/src/portfolio/optimizer.py`, with tests in `tests/test_optimizer.py`. The solver is scipy SLSQP (already on [O15](01-decisions.md#o15)); weights are rounded to 0.01% and every reported figure and constraint is rebuilt in Decimal. The pass bar is the frozen `PassBar` (margin 0.1, 126 holdout days). The cost note is computed but not used in ranking. Also built: `full_rebuild` (no turnover cap), the regime labels (`regime.py`: scikit-learn KMeans or hmmlearn GaussianHMM, fitted on a fixed window and labelled causally), best-mix-by-regime evaluation, and the input hash for run history (`run_log.py`). Library names are recorded in O15. Not yet built: M-opt-5 (the `RBAL` view and dashboard test), the append-only run table in the app layer, and the full-rebuild UI.

**Tests required:** known-answer tests for each function, constraint tests (no shorts, weight cap respected), a reconciliation test against `statistics.py`, and a holdout test that the pass bar cannot be changed after a run.

### Gap decisions (picked 2026-12-18, pending Adrian's sign-off)

Adrian picked the recommended option on items 1, 2, 5 to 6 and 8 to 12. Item 3 (cost) and item 4 (turnover cap) were revised by Adrian, as recorded below.

- **Lookback:** two years of daily returns.
- **Eligibility:** at least 252 trading days. Excluded names are listed with the reason.
- **Trading cost model:** per trade, not a flat rate. Adrian trades through Wealthsimple, where buying USD equities from a non-USD account costs about 2% in FX fees. The cost has two parts: an FX fee on every buy and every sell of a USD equity (default 2.0%, user-entered, source labelled as the broker's stated fee; Adrian chose to apply it to both sides, 2026-12-18), and a commission per trade (user-entered; no default is assumed). Costs are a note only: they do not enter the screen, the ranking, the optimizer or the pass bar (Adrian, 2026-12-18). Each proposal shows an estimated cost flag beside it. Settings hold the inputs. Nothing is hard-coded, and the broker is not called.
- **Turnover cap:** applies to incremental moves (proposed changes to the current book), default 20% of NAV one-way. A separate full-rebuild view shows a complete target book with its total cost, and is not subject to the cap.
- **Reporting threshold:** changes of 1 percentage point or more.
- **Cash:** a zero-volatility asset at the risk-free rate, with a cap.
- **Non-USD holdings:** USD returns, so FX moves sit in the covariance. Conversion uses the platform's existing FX layer (`fx_pairs`, and `fx_to_usd` on trades and cash rows, per [03-data-model](03-data-model.md)).
- **Benchmark:** a proposal is an improvement only if it beats both the current portfolio and equal weight over the same names.
- **Data gate:** refuse to run if any price is more than three trading days old.
- **Run history:** every run is stored with its inputs and a hash, append-only.
- **TP and SL:** a warning when a proposed weight would cross a paper level. No automatic action.
- **Pass bar:** six-month holdout. A proposal passes only if its holdout Sharpe beats both benchmarks.

### Regime-conditioned mixes (proposed, not approved)

Adrian wants to test whether different portfolio mixes do best in different market conditions. The test needs a regime label for each historical period, computed only from data available on that date.

- **Regime attributes (free, from the FRED set already pulled):** volatility level (VIXCLS), term slope (T10Y2Y), credit spread (BAMLH0A0HYM2), dollar strength (DTWEXBGS), and trend of the equity index. Unemployment (UNRATE) is a slow monthly input and is optional.
- **Option A: rule-based thresholds.** Each attribute is split into high, middle and low by fixed cut-offs chosen before the test. Simple and explainable, with a small number of regimes. *(Recommended first.)*
- **Option B: unsupervised clustering (chosen by Adrian, 2026-12-18).** For example k-means on standardised attributes. Needs a numerical library, so it needs an O15 entry first.
- **Option C: a hidden Markov model (chosen by Adrian, 2026-12-18).** Gives regime probabilities. Needs a library, and is the hardest to validate.
- **Note:** B and C are both chosen. Their library choices need `needs-decision` issues before any build.
- **Causality rule:** a label for date t uses only data up to t. Walk-forward, with the same purge and holdout discipline as the forex research (D11).
- **Mix evaluation:** for each regime, find the mix with the best Sharpe using only the regime's past periods, then test it on the regime's later periods. Report how often the best mix in one regime still wins in the next.
- **Output:** a table of regime, best mix, out-of-sample Sharpe and the number of periods behind it. A regime with too few periods shows as unavailable, not guessed.

Open for Adrian: confirm the attribute list, and approve the O15 library entries for clustering and HMM.

## Equity backtest (issue #722)

`packages/portfolio/src/portfolio/backtest.py` runs one fixed rule over stored daily closes (`market.prices_daily`), with Decimal maths and no I/O. It is research only: it books no P&L, writes nothing to the portfolio and sends no order ([D11](01-decisions.md#d11)).

- **No lookahead.** A rule receives only the bars up to and including day t. The weight chosen at close t is traded at close t and earns the return to close t+1. A causality test changes later prices and checks that earlier decisions do not move.
- **Rules shipped:** buy and hold, and a simple moving average cross (in cash during warm-up).
- **Costs.** FX fee of 2% per side on the traded fraction of NAV (the broker's stated fee on USD equities, default). Commission is a per-trade fraction of NAV with no default, reported as "not set". Gross and net returns are both reported.
- **Outputs:** net and gross total return, annualised Sharpe (risk-free rate input, default 0, because the curve layer is not wired here), max drawdown with its peak and trough, trade count, total cost, and the data vintage (source, retrieval time, first and last day, adjusted flag) and cost assumptions.
- **Not built yet:** an API route and web view. Those need a separate issue.

## Forex research

`packages/forex` keeps `fxdata` (Dukascopy download, 15m Parquet store) and `research` (features, meters, metrics, walk-forward, ledger, `fvg_mc`, `setup_mc`) unchanged in behaviour. Its rules are preserved and tested:

- causal features;
- 96-bar purge;
- 6-month sealed test blocks;
- a final holdout from 2026-08;
- an append-only ledger with freeze before score;
- the pass bar: beat both baselines on Brier and log loss in at least 14 of 20 runs.

The suite exposes read-only results to `FX`, and never books P&L ([D11](01-decisions.md#d11)).

## Comparable companies and precedent transactions (#719)

Trading multiples cross-check the DCF. The maths is in `erp_engine.multiples` (`packages/engine`, stdlib-only, Decimal). It is not a valuation, so it does not change the engine's golden values.

- **Definitions.** Market cap = price x diluted shares. EV = market cap + total debt - cash. EV/EBITDA and EV/Sales use LTM EBITDA and LTM revenue. P/E uses LTM diluted EPS. A zero or negative denominator gives "n/m". A missing input gives "Unavailable" with the missing fields named. It never gives zero.
- **Peer table.** `GET /api/comps/{instrument_id}?peers=<ids>` returns the subject, the peers and median, mean, high and low over the available values. Each company row carries its source and as-of date. Until the free data connectors (#720) supply peer fundamentals, every row is "Unavailable" and names the missing source. The peer set is a user-chosen list of instrument ids (at most 50). Without `peers`, the saved set is used; `peers` overrides it. Statistics add the 25th and 75th percentile (linear interpolation). `GET`/`PUT /api/comps/{instrument_id}/peers` read and replace the saved set (table `val.peer_sets`, one row per subject; `PUT` is behind the write guard). The response also carries a `bridge`: the `erp_engine` fair value and belief band (p10, p90), and the implied equity value per share at the peer p25, median and p75 for EV/EBITDA, EV/Sales and P/E, with the median's gap to the DCF fair value. All of it is Decimal maths in Python (`app/api/valuation/comps_bridge.py`). A missing or non-positive subject metric, or a non-positive implied equity value, shows as unavailable with the reason.
- **Precedent transactions.** `POST /api/comps/precedents` takes manually entered deals (EV, LTM revenue, LTM EBITDA, source, as-of) and returns EV/LTM revenue and EV/LTM EBITDA with summary statistics. Deals are not stored, because no free database exists.
- **Not yet built.** Storing precedent deals, consensus or forward multiples (out of scope), and the browser panel.
