# Project Assessment: Options Pricing and Quantitative Research Platform

**Assessed:** `main` at commit `e48c12d` (working tree clean at start, no code changed)
**Date:** 2026-11-12
**Scope:** the whole repository: `src/options_platform` (web app, market data, pricing), `src/nd_geometry` (DCF belief densities, option density, reverse DCF, backtests), `tests/`, and the documentation.
**Constraints followed:** no application code, tests, or configuration changed; no commits, pushes, or history changes. The only file added is this report. Issues were created in the configured remote.

---

## A. Executive summary

**Overall condition.** The vanilla pricing core is correct on every check run: Black-Scholes-Merton prices match an independent quadrature to about 1e-12, Greeks match finite differences, and the American tree converges as expected. The layers built on top of it are not yet reliable enough to present their outputs as market-implied probabilities. The risk-neutral density (RND) violates no-arbitrage for steep smiles and produces invalid mass on real short-dated chains, and the code silently renormalises that mass. The default combined view uses a correlation structure that differs from its documented prior. The DCF belief bands are too narrow on the one company tested. The `nd_geometry` package, about 6,300 lines, has 43 existing tests in the files that import it, plus 20 new golden tests in `tests/nd_geometry/`.

**Most important findings**

1. The RND is not arbitrage-checked. Invalid mass is clipped and silently renormalised. On a steep synthetic smile, raw mass reaches 1.23 and the mean lands 8% below forward. On the real NFLX one-day chain, raw mass is 0.999 and negative mass is 16.1 percent of positive mass; the earlier 1.16 raw-mass figure does not reproduce. (#1)
2. Density wings are extrapolated well beyond the quoted strikes, with no disclosure. Up to 15% of normalised probability sits below the lowest quote. (#2)
3. The implied-vol solver returns wrong values silently whenever vega is near zero. All 318 wrong results in a 1,500-case grid had vega below 1e-9. (#3)
4. Quote quality is not enforced. Zero bids fall back to stale last trades, crossed markets are accepted, and 66%-wide quotes pass. On the NFLX 2027-01-15 chain, 60% of surface points use a stale last trade. (#4)
5. The volatility surface has no moneyness band. Penny quotes at strikes up to 2,660, against a spot of 63, dominate the surface and produce IVs near 500%. (#5)
6. The `/api/combined` defaults (WACC build plus per-year inputs) produce 666 correlation pairs, all +0.25. None of the intended DCF priors apply, and the belief band is about 12% narrower than the intended prior gives. (#6)
7. `nd_geometry` has tests (43 existing, 20 new golden), but no coverage figure has been measured since they were added. (#7)
8. On NFLX, the DCF belief bands hold 44% of outcomes in the 80% band, against a target of 80%. The CLI's recommended range width of about 3 is not supported by this company, and it cites a dataset that is not in the repository. (#8)

**Biggest mathematical risks.** The RND's arbitrage and normalisation behaviour (#1), undisclosed wing extrapolation (#2), and the mean not matching the forward on real chains (-0.05% to -1.6%, never checked).

**Biggest numerical stability risks.** Silent IV failures (#3), the 300-step tree's error of up to 0.009 (#9), the WACC guard firing mid-sampling (#10), and the 1-day RND's sensitivity to clipping.

**Most significant analytical limitations.** No dividend yield is sourced; `q` is 0 everywhere (#14). Probability language is used for outputs that are risk-neutral or for a product of incompatible densities (#12, #13). Belief distributions are not calibrated (#8).

**Most important architectural problems.** Two packages with overlapping scope and duplicated pricing math (`nd_geometry/option_combine.py` re-implements BSM and implied-vol bisection). Untested core. Runtime coupling through `sys.path` insertion. Dead and duplicated code (`response_geometry.py`, 1,878 lines). Stale documentation (#20, #21, #22).

---

## B. Reference specification compliance

**No reference specification is present in the repository.** There is no `docs/` directory, no specification or methodology file, and none in git history or on any branch (the only branches are `main` and `combined-tool`, and `combined-tool` is fully merged into `main`). Compliance was therefore assessed against the README, ROADMAP, and the 13 functional areas in the assessment brief. This is a gap in its own right (#22). If a specification exists outside the repository, the matrix below should be re-checked against it.

| # | Functional area | Status | Evidence |
|---|---|---|---|
| 1 | Market data acquisition | Partial | yfinance adapter and a local terminal quote endpoint. One expiry per call. The adapter reads only bid, ask, last and implied vol from the chain; volume and open interest are not read, and `OptionRow` has no field for them. |
| 2 | Data normalisation and quality control | Missing in practice | No crossed-market, stale-quote, or intrinsic-violation checks (#4). |
| 3 | Options contract and market representation | Partial | `domain.py` models exist. `contract_multiplier` is never used. Past expiries are rejected (historical chains cannot be represented). |
| 4 | Quantitative pricing | Implemented and verified | BSM vs quadrature to 2.4e-12. CRR convergence checked (#9 on step count). |
| 5 | Implied volatility and Greeks | Implemented, with defects | Closed-form Greeks verified. IV silently wrong at zero vega (#3). FD Greeks fail at low vol (#19). Vanna, volga, charm, vomma are absent. |
| 6 | Volatility analytics and probability distributions | Implemented, with defects | Surface (#5). RND (#1, #2). Combined view (#13). |
| 7 | Options flow and positioning | Missing | No volume, open-interest, put/call, unusual-activity, sweep, or gamma-exposure analytics. |
| 8 | Equity intelligence and signals | Partial | DCF from filings, reverse DCF, and "cheapest story" exist. No composite scoring, no 5/10/20-day horizon, no signal validation (#8). |
| 9 | Options strategy analysis | Missing | `strategies/` is an empty package (0 lines). |
| 10 | Risk analytics | Missing for options; partial for beliefs | `risk/` is empty. Monte Carlo risk events in `nd_geometry/probability.py` exist (#11 defect). |
| 11 | Historical backtesting | Partial | Point-in-time DCF backtest against filings (annual, 1 to 3 years). No options backtest, no costs, no walk-forward. |
| 12 | Portfolio and trading research | Missing | `portfolio/` is empty. |
| 13 | API and presentation layers | Implemented, with gaps | FastAPI endpoints and a Plotly UI. Input validation and access control gaps (#15). Probability wording (#12). Function-level tests only; no HTTP-level tests (`httpx` is absent). |

**Deviations from the ROADMAP.** The ROADMAP's "Next" items remain open: `analytics`, `backtesting`, `flow`, `portfolio`, `risk`, `strategies` are still empty; `signals/` is empty and mispricing still lives in `pricing/signals.py`; web tests still call functions directly. The ROADMAP does not mention `nd_geometry` at all, which was added after it was written (#22).

**Missing functionality is not counted as a defect** in this report. The items in rows 7, 9, 10 (flow and strategies), 12 (portfolio), and the higher-order Greeks are unimplemented. They are listed for the roadmap only.

---

## C. Project inventory

**Repository.** Two Python packages and one static frontend.

| Component | Size | Role |
|---|---|---|
| `src/options_platform/` | 1,297 lines, 21 files | FastAPI app, yfinance adapter with disk cache, BSM, CRR, FD Greeks, IV solver, smile, mispricing, `combined.py` bridge |
| `src/nd_geometry/` | 6,258 lines, 38 files | DCF from SEC XBRL, belief sampling, output polytopes, option density, reverse DCF, backtests, Monte Carlo risk events, CLI, HTML report |
| `src/options_platform/web/static/` | HTML, JS, CSS, vendored `plotly.min.js` | Two pages: `index.html` (options), `combined.html` (market vs DCF) |
| `tests/` | 372 lines, 8 files, 46 tests | All pass (`pytest`, about 2 to 3 s) |

**Architecture.** `options_platform.combined` imports `nd_geometry` by inserting its `src` directory into `sys.path` at request time (`src/options_platform/combined.py:19-22`). The two packages share no interface beyond the `Snapshot`/`OptionRow` objects, which `nd_geometry` reads by attribute.

**Data sources.**
- yfinance: option chains, one-year daily closes, `^IRX` (13-week bill) for the rate.
- SEC EDGAR: company facts (XBRL) and the ticker table, requiring a contact in `ND_SEC_USER_AGENT`.
- Yahoo chart endpoint (`nd_geometry/prices.py`): share price and split history.
- A local "Bloomberg-style terminal" endpoint at `127.0.0.1:8080` for the stock quote, with yfinance as fallback.

**Storage.**
- `data/cache/` (gitignored): option snapshots, 15-minute TTL.
- `.cache/` (not gitignored; two binaries are tracked): SEC responses, 24-hour TTL. The path is relative to the working directory (#21).
- In-memory dict in the web app (`app.py:37`), never evicted (#15).

**Dependencies.** Pinned in `requirements.txt` (numpy, scipy, pandas, polars, duckdb, pydantic, fastapi, yfinance, plotly, streamlit, and others). `pyproject.toml` lists the runtime set without versions. Streamlit is still listed as a dependency, although commit `ce2fea8` replaced the Streamlit front end with FastAPI.

**Testing infrastructure.**
- 46 tests pass. Coverage with `pytest-cov`: `options_platform` 64% in total. `bsm.py` 100%, `implied_vol.py` 100%, `signals.py` 100%, `binomial.py` 89%, `market_data.py` 56%, `combined.py` 33%, `web/app.py` 46%.
- `nd_geometry`: 43 existing tests in the files that import it, plus 20 new golden tests in `tests/nd_geometry/`. Coverage has not been re-measured.
- `ruff check src tests` reports 366 findings (see #20).

**Dead or unused code.** Modules with no importers inside the repository: `nd_geometry/baseline.py`, `dashboard.py`, `history.py`, `refine.py`, `topology.py`. `response_geometry.py` (1,878 lines) has redefinitions and unused locals (#20).

---

## D. Pricing accuracy assessment

### D.1 Black-Scholes-Merton (verified)

- **Method.** Independent check by numerical integration of the risk-neutral lognormal payoff (`scipy.integrate.quad`), with no Black-Scholes formula used.
- **Result.** Eight cases spanning dividends, negative rates, a one-hour expiry, 200% vol, and deep out-of-the-money. Largest absolute difference: call 2.4e-12, put 5.7e-14. Put-call parity residual at most 7e-15.
- **Conventions.** Theta is per year (the API converts to per day using 365). Vega is per 1.00 of vol (the API divides by 100 for "per vol point"). Rho is per 1.00 of rate. All consistent.
- **Boundaries.** Zero vol raises `ValueError` (by design). Vol 1e-8 returns intrinsic value. One-hour ATM theta is -3,992 per year, consistent with the 1/sqrt(T) blow-up. No NaN observed.
- **Verdict.** Correct.

### D.2 Greeks (verified for closed form; defect at low vol)

- Closed-form delta, gamma, vega, theta, rho match central finite differences on the closed-form price to at least six significant digits for call and put cases tested.
- `fd_greeks` (used for American options) matches the closed form for vol at or above 0.0005 but raises below it (#19).
- **Verdict.** Correct for European closed form. Finite-difference path has an edge defect.

### D.3 Cox-Ross-Rubinstein tree (verified with limits)

- Up/down factors, risk-neutral probability with `q`, backward induction, and early-exercise `max` are all in the standard form (`binomial.py:31-50`).
- **American call with q=0** equals European BSM: difference -0.020 at 100 steps, -0.002 at 1,000. Verified.
- **American put, S=K=100, r=5%, vol 20%, T=1:** 6.0824 (100 steps), 6.0888 (500), 6.0896 (1,000), 6.0901 (3,000). Converging to about 6.090.
- **European convergence is oscillatory**, not monotone: a strike-95 case gives +0.026 at 50 steps, +0.011 at 200, -0.0008 at 800, +0.0010 at 2,000. The default of 300 steps has a maximum error of 0.0094 across nine European cases. See #9.
- **Discrete dividends:** not modelled. Only the continuous yield `q` is supported. This is a missing feature, not a defect, but the UI's "early exercise premium" for dividend payers rests on the continuous approximation.
- **Verdict.** Correct form. Accuracy at the default step count is not adequate for presenting small premia.

### D.4 Implied volatility (confirmed defect)

- **Method.** Brent root-finding on the BSM price with bounds [1e-4, 5], `xtol=1e-10` (`implied_vol.py:16-31`). Prices below intrinsic are correctly rejected (verified: "market price below model value at minimum vol").
- **Defect.** On a grid of 1,500 cases (S=100; K in {50, 80, 100, 120, 200}; T in {1 hour, 1 day, 7 days, 0.25, 2 years}; r in {-1%, 0, 5%}; vol in {1%, 10%, 50%, 150%, 300%}; q in {0, 3%}; calls and puts), 318 round trips return a wrong vol with no error. In 305 of them the solver returns exactly the lower bound 1e-4. All 318 have vega below 1e-9. The function cannot distinguish "vol is 0.0001" from "the price does not depend on vol". See #3.
- **Verdict.** Silent wrong output in an identifiable regime. Confirmed software defect.

### D.5 Model consistency

- BSM and CRR agree for European options within tree error (D.3).
- Closed-form and finite-difference Greeks agree (D.2).
- Put-call parity holds with dividends.
- Model limitations are partly communicated in the UI ("American IV can differ a little", "Solved with European BSM"). The American path has no equivalent note on the tree error (#9).

### D.6 Mispricing signals

- `mispricing` computes model-minus-market price gap and market-minus-model IV gap with opposite sign conventions (#18). The docstring describes only the price convention.
- The UI says "A gap is not an edge" and lists spread and stale quotes as causes (`app.py`, `/api/price`). That is the correct caution. The stale-quote path it warns about is itself produced by #4.

---

## E. Volatility and probability distribution assessment

### E.1 Implied volatility surface

- **Construction.** Out-of-the-money mids, one IV per point, then `scipy.griddata` linear interpolation over (strike, days-to-expiry) on a 40 by 30 grid (`app.py:430-433`).
- **Defects.**
  - Mids use stale last trades (#4).
  - No moneyness band, so the x-axis spans every strike the chain lists (#5). On NFLX 2027-01-15, strikes run from 0.5 to 2,660 and 492 rows have strikes above twice spot.
  - Unsolvable or extreme IVs are kept (#3, #5). 38 of 258 points on that chain have IV below 2% or above 200%.
  - Dividend yield is fixed at 0 (#14).
- **Missing.** No arbitrage checks of any kind: no calendar-spread (total-variance monotonicity in expiry) check, no butterfly check, no no-arbitrage check across strikes, no extrapolation policy. Linear interpolation over scattered points can produce economically implausible values between expiries. This is a missing feature with a risk, recorded here, not a confirmed defect.
- **Verdict.** Not a coherent market-implied surface on real data without the fixes above.

### E.2 Skew and term structure

- Per-expiry ATM IV uses the strike closest to spot; skew is IV at 95% minus IV at 105% of spot. These are sound conventions.
- The "near is higher" and "far is higher" readings use a 2-vol-point threshold with no justification.
- **Verdict.** Reasonable definitions, with arbitrary thresholds and inputs contaminated by #4 and #5.

### E.3 Risk-neutral density

**Breeden-Litzenberger form (verified correct).** The density is `e^{rT} d²C/dK²` (`option_combine.py:136-137`). On a flat 25% vol chain with strikes 60 to 150 (calls and puts), the recovered density matches the true lognormal:

- Mean 102.020 against forward 102.020.
- p5, p50, p95 = 75.10, 100.44, 134.33 (truth 75.10, 100.44, 134.33).
- L1 density error 0.0000.
- With 1% multiplicative noise on prices: L1 error 0.0082; p5 74.84 against 75.10. Acceptable for this purpose.

**Defects.**

1. **No no-arbitrage check, and silent renormalisation (#1).** When the fitted smile implies a call price rising in strike, raw mass exceeds 1 and the code normalises it away.
   - Synthetic curvature sweep (vol = 0.22 - 0.10 ln(K/F) + c ln(K/F)^2, quotes 60 to 150): c=0.4 raw mass 1.032, mean/forward 0.983; c=0.8 raw mass 1.232, mean/forward 0.922, p5 36.3 against a truth of 75.1 for flat vol.
   - Real chains: NFLX 1 day, raw mass 0.999 with negative mass 16.1 percent of positive mass, clipped to zero. NFLX 22 days, raw mass 1.062, mean -1.57% against forward. NVDA 22 days, mean -1.11%.
   - The integrate-to-one check cannot detect discounting errors, because normalisation absorbs `e^{rT}`. The mean check can.
2. **Undisclosed wing extrapolation (#2).** The grid runs from 0.5 times the lowest strike to 1.5 times the highest, and the quadratic smile is extrapolated across it. Normalised mass beyond the quoted range reaches 0.138 below the lowest quote (NFLX 22 days) and 0.080 (NFLX 1 day), and 0.154 in the synthetic skew case.
3. **Sensitivity to rate.** A 4-point error in the rate used (4% true, 0% used) on flat vol moves the mean by -3.5%. The rate source is the 13-week bill, converted from a percent to a decimal without a conversion to a continuously compounded rate. At a 4.1% quote that conversion is on the order of 5 to 10 basis points, so this is a note, not a defect.

**Numerical differentiation.** Second derivatives are taken by `np.gradient` twice on a 2,000-point grid with no smoothing. Price noise is amplified, which is why the density is clipped to zero rather than regularised. Negative values are then handled by clipping (#1). The one-day density demonstrates the consequence.

**Smile fit.** Unweighted quadratic least squares in log-moneyness, with one robust pass at 3 MAD. No weighting by vega, open interest, or spread. Fit RMSE was 0.22 to 2.8 vol points on the real chains.

**Probability calculations.** Quantiles interpolate the normalised CDF; `prob_above` is `1 - CDF`. Both are arithmetically sound given the density. Their validity depends on #1 and #2.

**Risk-neutral versus real-world distinction.** The module docstrings and the combined-view explanation say "risk-neutral" in places (`option_combine.py:1-14`; `combined.py:107-110`). The `/api/price` and surface notes do not (#12). The combined "probability above market" is a product of a risk-neutral density and a subjective belief, which has no stated estimand (#13).

**Verdict.** The Breeden-Litzenberger method is implemented correctly for smooth, arbitrage-free inputs. The result is not validated, and it is not flagged when it is invalid. Not reliable as presented.

### E.4 Synthetic recovery summary

| Case | Raw mass | Mean / forward | Quantile error vs truth | Verdict |
|---|---|---|---|---|
| Flat 25% vol, dense quotes | 1.000 | 1.000 | 0 | Pass |
| Flat 25% vol, 1% price noise | 0.9999 | 1.000 | p5 off by 0.26 | Pass |
| Mild curvature c=0.2 | 1.001 | 0.9995 | small | Pass |
| Curvature c=0.4 | 1.032 | 0.983 | p5 68.3 vs 75.1 | Fail (#1) |
| Curvature c=0.8 | 1.232 | 0.922 | p5 36.3 vs 75.1 | Fail (#1, #2) |
| Wrong rate used (4 points) | 1.000 | 0.965 | mean -3.5% | Sensitivity |

---

## F. Market data assessment

**Provider reliability.** The data comes from yfinance, which is unofficial and has no service guarantee. Its terms of use should be checked before any commercial use. This is acceptable for the stated proof-of-concept scope. The adapter abstraction (`MarketDataProvider`, `Snapshot`) exists, but there is one implementation, and `Snapshot` lacks dividend, volume, open interest, currency, exchange and multiplier fields, so a second provider would require changes outside the adapter.

**Options chain quality (verified on cached snapshots, dates 10 and 11 November 2026).**

| Snapshot | Spot | Days | Rows | Calls with bid below intrinsic | Zero-bid rows with stale last | Notes |
|---|---|---|---|---|---|---|
| AAPL 2027-02-19 | 348.51 | 99 | 142 | 36 | 26 | Put at strike 5: bid 0, ask 0.02, last 0.01 |
| NFLX 2026-11-13 | 63.40 | 1 | 82 | 12 | 30 | Negative mass in RND (#1) |
| NFLX 2026-12-04 | 63.32 | 22 | 67 | 7 | 14 | |
| NFLX 2027-01-15 | 63.22 | 64 | 741 | 27 | 187 | Strikes 0.5 to 2,660 (#5) |
| NFLX 2027-03-19 | 63.39 | 127 | 87 | 8 | 17 | Call strike 5 with last 72 above spot |
| NVDA 2026-12-04 | 168.89 | 22 | 89 | 4 | 4 | |

- Calls with bid below intrinsic are no-arbitrage violations in the source data. Most sit in-the-money, which the RND drops, but they appear unflagged in `/api/market`.
- Strikes far from the spot, with split-adjusted or non-standard deliverables, have no field identifying the contract multiplier.
- **Freshness.** Snapshot-level `fetched_at` only. No per-quote timestamp. No staleness check.
- **Completeness.** One expiry per call. If the requested expiry is not listed, the nearest one is silently substituted. A request for 2030-06-01 returned 2030-01-18 with no note (verified).

**Historical data.** Free end-of-day option history is not used anywhere in the code. The point-in-time backtest uses SEC filings, not options. The domain model rejects past expiries (`OptionContract` validator), so historical chains cannot be represented at all. No provenance tags distinguish observed, derived, or stale values beyond a few explanatory notes.

**Data normalisation.** Strikes, expiries and types are normalised. Quotes are not validated (#4). Currency and exchange are not used. Time is calendar days over 365 for option maturity, but realised vol annualises with 252 trading days. This is a convention mismatch, small in effect, and not yet tied to a defect.

**Corporate actions.** Share-price history is split-adjusted (`prices.py`). Option strikes are not normalised, so split-adjusted contracts appear as strikes of 0.5 to 12.5 on NFLX (#5). Dividends are absent (#14).

**Data integrity conclusion.** Poor quotes do contaminate the outputs. The surface uses stale last trades for up to 60% of its points on a real chain (#4), and the RND's clipping converts an invalid density into a presented one (#1).

---

## G. Options flow and positioning

**Not implemented.** There are no flow analytics: no volume-versus-open-interest ratios, put/call ratios, unusual-activity detection, sweep or block detection, trade classification, expiration or strike concentration, implied-volatility change tracking, gamma exposure, or dealer-positioning estimates. Open interest exists only as an optional field in `domain.OptionQuote`, and the adapter does not populate it.

No claim about flow predictiveness or positioning is made or supported by the code. The assessment brief's concern about treating open interest as dealer positioning does not apply, because the repository does not do so. This is missing functionality (roadmap item), not a defect.

---

## H. Equity intelligence assessment

**What exists.**
- Company DCF from SEC XBRL: revenue, EBIT margin, tax, capex, D&A, working capital, reinvestment, WACC, terminal growth, with ranges taken from the company's own history (`filings.py`).
- Belief sampling (uniform, triangular, or truncated normal, optionally with a Gaussian copula).
- Reverse DCF: the single-driver solve and the belief-weighted "implied drivers" (`reverse.py`).
- A "cheapest story": the minimum sum of squared half-width moves that reproduce the market price (`story.py`).
- A point-in-time backtest of forecasts against later filings, and a PIT of the market price within the DCF belief (`backtest.py`).

**DCF arithmetic (verified).** The free cash flow, mid-year discounting, and Gordon terminal value follow the stated conventions. On a hand-computed example (revenue 100 flat, 10% margin, 25% tax, WACC 10%, growth 2%, 10 shares, net debt 50), the enterprise value is 92.092237 and the per-share value 4.209224, matching the code to six decimals. Terminal-value share 0.67621 matches.

**Reverse DCF (verified).** The sign logic that decides "needs more than high" or "needs less than low" is correct for increasing and decreasing drivers, and the solves match a closed-form case (x = 0.85 for p = 7 with y = 0.5).

**Composite scoring.** None exists. There is no combined signal score. The "cheapest story" cost is a heuristic, not a likelihood, and the code says so.

**Predictive value.** Not demonstrated. The one backtest on NFLX is miscalibrated (#8). The `price_rank_correlation` function uses a Spearman correlation on at least five observations with no significance test, which cannot support a claim of predictive value.

**Methodology risks (potential, magnitude not measured).**
- Stock-based compensation is not deducted as an expense. Operating cash flow includes its add-back, and the cash-conversion gap that stands in for reinvestment is clipped at zero (`filings.py:299`, range floor 0.0), so negative gaps never reduce value.
- Net debt excludes operating leases (stated in the code). Noncontrolling interests and preferred stock are not deducted; the code does not mention them.
- The NWC base of 10% and the growth fade are hand-set assumptions.
- WACC (8% to 12%) and terminal growth (1% to 3%) are assumptions unless overridden. Per-share values are therefore assumption-driven.

**Signal interpretation.** The page and CLI describe the DCF output as "belief mass at or above the market", which is appropriate. The combined view's "probability above market" is not (#13).

---

## I. Strategy and risk assessment

**Strategies.** Not implemented. `strategies/` is empty. No payoff diagrams, breakevens, multi-leg aggregation, margin, assignment, or transaction-cost model exist.

**Portfolio and options risk.** Not implemented. `risk/` and `portfolio/` are empty. No position-level or portfolio Greeks, no scenario analysis for underlying or volatility shocks, no concentration measures.

**Monte Carlo risk events (`nd_geometry/probability.py`).**
- Events are independent by default. With a correlation matrix, a Gaussian copula links them, and marginal probabilities are preserved.
- Verified: requested marginals 0.20 and 0.05 with correlation 0.7 gave observed 0.2009 and 0.0503, and a joint frequency of 0.0394 against 0.0100 under independence.
- `quantile_profile` passes the wrong correlation submatrix when the varied input is an event (#11).

**Misleading risk metrics.** The `/api/price` "expected move" (one-sigma of the lognormal under the input vol) is a risk-neutral band, presented as "roughly 2 in 3 outcomes should land inside it" (#12).

---

## J. Backtesting assessment

**Methodology.**
- Forecast origin is each fiscal year-end with enough history. Inputs are rebuilt from facts filed on or before the 10-K filing date (`Facts.as_of`, `filings.py:112-113`). This is correctly point-in-time.
- Realised outcomes come from the latest filing for each period, which includes restatements. That is appropriate for the realised side.
- Forecast horizons: 1 to 3 fiscal years. The brief's 5, 10 and 20 trading-day horizons are not implemented, and nothing is evaluated on prices in that window.

**Biases and leakage.**
- **In-sample tuning (#8).** The recommended `range_width` of about 3 is derived from a "25-company backtest" (`company.py:162`) whose dataset is not in the repository. `calibrate_width` is run on the same kind of sample it recommends, so the recommendation is not out-of-sample.
- **Hand-set priors.** Correlation priors, the growth fade, NWC base, WACC and terminal-growth ranges were chosen by hand and are not validated.
- **Survivorship.** Baskets are chosen by the user from current SEC filers. Companies that stopped filing are not covered. Not stated in the code.
- **Overlap.** Rows from one origin share a PIT across horizons and metrics, so the KS p-values are not valid as stated. The code's own comment acknowledges this.

**Results (verified on NFLX, 13 origins, 105 forecasts, 1,000 draws).**

| Metric | Horizon | 80% band coverage | 50% band coverage | Mean PIT | KS p |
|---|---|---|---|---|---|
| Revenue | +1 year | 54% | 38% | 0.38 | 0.14 |
| EBIT | +1 year | 46% | 23% | 0.71 | <0.01 |
| EBIT | +3 years | 36% | 9% | 0.83 | <0.01 |
| Cash-flow proxy | +1 year | 50% | 25% | 0.73 | <0.01 |
| Cash-flow proxy | +3 years | 20% | 20% | 0.85 | <0.01 |

Overall: the 80% band holds 44%, the 50% band 25%, mean PIT 0.68. Beliefs are too narrow and biased low for this company. A width multiplier of 3, the CLI's suggestion, gives 54% coverage; a multiplier of 4 gives 60%. Sample sizes are 10 to 13 per row, so each coverage figure carries a binomial standard error of about 11 to 16 percentage points.

**Price check.** `price_check` compares the market price with the DCF belief at each origin and the forward 365-day return. It is labelled as not a forecast calibration, which is correct. The price-rank correlation has no significance test (H).

**Reproducibility.** Seeds are fixed (default 0). The SEC inputs are cached on disk. The basket used for the published width recommendation is not committed (#8).

---

## K. Technical assessment

**Architecture.** Two packages in one repository with overlapping but unshared responsibilities. The web app depends on `nd_geometry` through a runtime `sys.path` insertion (`combined.py:19-22`), which makes the dependency invisible to packaging and to static analysis. Three entry points (`combined.py`, `option_combine.main`, `company.main`) duplicate the pipeline with small differences.

**Duplicated mathematics.** `nd_geometry/option_combine.py` re-implements BSM (`_bsm_call`, lines 30-34) and implied-vol bisection (`implied_vol_call`, lines 37-49), in addition to `options_platform.pricing.bsm` and `implied_vol.py`. The two copies agree today, but nothing ensures they stay in step. `backtest.py:118-122` recomputes NOPAT and the cash-flow proxy separately from `dcf.project`, with a different definition, documented but not tested against each other. The brief asks specifically about this, and the answer is yes.

**Code quality.** Ruff: 366 findings, of which 306 are line length (E501), 25 are `zip` without `strict` (B905), 10 unused imports (F401), 10 unsorted imports (I001), and 3 unused variables (F841) and 2 redefinitions (F811) in `response_geometry.py`. Several functions lack type hints or docstrings. Module docstrings are otherwise helpful.

**Numerical engineering.**
- float64 throughout. No overflow observed in the tested ranges.
- BSM at very small maturities (1e-6 years) is stable.
- Bisection (`implied_vol_call`) runs 200 iterations, which is slow but convergent.
- Second derivatives by `np.gradient` on 2,000 points with no smoothing (E.3).
- `gaussian_kde` uses default bandwidth with no check for degenerate draws.
- The combined product normalises when overlap exceeds 1e-12 (`option_combine.py:177`), a threshold so low that noise can be normalised into a density (#13).
- Clipping negative densities to zero (`option_combine.py:137`) is the main numerical choice that conceals invalid mass (#1).

**Performance.** Top-down NFLX analysis takes 1.8 s. The default combined analysis takes 34.1 s at 2,000 draws, synchronously, including a possible SEC download (#17). The backtest takes 0.5 s for NFLX.

**Security.**
- No authentication or rate limiting in code. The ROADMAP says the site is behind Cloudflare Access; that configuration was not inspected and is unverified.
- The ticker is not validated and is placed into an internal URL (`app.py:32, 60-66`). Test inputs `AAPL?x=1` and `../../other` produced altered internal URLs (#15).
- The in-memory cache has no size bound (#15).
- No credentials, tokens or keys were found in tracked files by a pattern scan. The SEC contact is read from the environment, which is correct.
- Error responses expose exception text (for example, "vol must be positive") through the global `ValueError` handler. This is low risk for a single-user tool.

**Logging and error handling.** No logging module. CLIs use `print`. The web app maps `ValueError` to HTTP 400 and lets other exceptions become 500s. Failures in the belief sampling surface as generic errors (#10).

**Testing.** See section M for the cross-cutting view. The existing 46 tests cover `options_platform` pricing, domain validation, the market-data cache, and the API function signatures. They test textbook prices, parity and round trips, which are correct, but none of them would have caught any defect in this report.

---

## L. Prioritised findings

Defect classes: **MD** confirmed mathematical defect; **SD** confirmed software defect; **DI** data integrity issue; **MS** methodological limitation or statistical risk; **MF** missing functionality (not a defect); **AR** architecture recommendation; **UV** unverified.

| Rank | Issue | Severity | Class | Finding |
|---|---|---|---|---|
| 1 | [#1](https://github.com/adriandelicdesouza/options-pricing-model/issues/1) | Critical | MD, DI | RND not arbitrage-checked; invalid mass clipped and renormalised; mean off forward on real chains |
| 2 | [#2](https://github.com/adriandelicdesouza/options-pricing-model/issues/2) | High | MS | Density wings extrapolated beyond quotes, undisclosed (up to 0.15 of mass) |
| 3 | [#3](https://github.com/adriandelicdesouza/options-pricing-model/issues/3) | High | SD | IV solver silently returns wrong values where vega is near zero (318 of 1,500) |
| 4 | [#4](https://github.com/adriandelicdesouza/options-pricing-model/issues/4) | High | DI | Stale last trades used as mid; crossed markets and 66%-wide quotes accepted |
| 5 | [#5](https://github.com/adriandelicdesouza/options-pricing-model/issues/5) | High | SD, DI | Surface has no moneyness band; penny quotes at strikes up to 2,660 dominate |
| 6 | [#6](https://github.com/adriandelicdesouza/options-pricing-model/issues/6) | High | SD | Combined defaults apply no DCF priors to per-year and WACC inputs; belief sd about 12% too wide versus the intended prior |
| 7 | [#7](https://github.com/adriandelicdesouza/options-pricing-model/issues/7) | High | (testing gap) | `nd_geometry` had no tests; golden tests now added in `tests/nd_geometry/` (coverage not re-measured) |
| 8 | [#8](https://github.com/adriandelicdesouza/options-pricing-model/issues/8) | High | MS | DCF beliefs miscalibrated on NFLX (44% in 80% band); recommended width unsupported and in-sample |
| 9 | [#9](https://github.com/adriandelicdesouza/options-pricing-model/issues/9) | Medium | MS, SD | 300-step tree default has errors to 0.0094; oscillating convergence; premia shown without error |
| 10 | [#10](https://github.com/adriandelicdesouza/options-pricing-model/issues/10) | Medium | SD | WACC/terminal-growth guard checks the wrong range; fails mid-sampling |
| 11 | [#11](https://github.com/adriandelicdesouza/options-pricing-model/issues/11) | Medium | SD | `quantile_profile` passes the wrong correlation submatrix (copula silently independent) |
| 12 | [#12](https://github.com/adriandelicdesouza/options-pricing-model/issues/12) | Medium | MS | Expected-move text presents risk-neutral bands as outcome frequencies |
| 13 | [#13](https://github.com/adriandelicdesouza/options-pricing-model/issues/13) | Medium | MS | Combined product mixes a risk-neutral density with a subjective belief; no estimand |
| 14 | [#14](https://github.com/adriandelicdesouza/options-pricing-model/issues/14) | Medium | DI, MS | Dividend yield never sourced; q = 0 applied silently |
| 15 | [#15](https://github.com/adriandelicdesouza/options-pricing-model/issues/15) | Medium | Security | Ticker unvalidated in internal URL; unbounded cache; no code-level rate limit or auth |
| 16 | [#16](https://github.com/adriandelicdesouza/options-pricing-model/issues/16) | Medium | MD (docs) | Polytope docstrings claim exactness for monotone models; multi-output hull is not exact |
| 17 | [#17](https://github.com/adriandelicdesouza/options-pricing-model/issues/17) | Low | Performance | Combined endpoint 34 s synchronous |
| 18 | [#18](https://github.com/adriandelicdesouza/options-pricing-model/issues/18) | Low | SD | Opposite sign conventions for price gap and IV gap |
| 19 | [#19](https://github.com/adriandelicdesouza/options-pricing-model/issues/19) | Low | SD | FD Greeks fail for 0 < vol < 0.0005 |
| 20 | [#20](https://github.com/adriandelicdesouza/options-pricing-model/issues/20) | Low | AR | Dead and duplicated code; 366 lint findings |
| 21 | [#21](https://github.com/adriandelicdesouza/options-pricing-model/issues/21) | Low | AR | SEC cache binaries tracked; cache path CWD-relative |
| 22 | [#22](https://github.com/adriandelicdesouza/options-pricing-model/issues/22) | Low | AR | Stale README and ROADMAP; no methodology or specification in the repository |

**Confirmed to work.** BSM prices and Greeks; put-call parity; CRR convergence for the American call and the American put limit; IV round trips in the regular regime; the Breeden-Litzenberger formula on smooth arbitrage-free inputs; the copula's marginal preservation; the DCF arithmetic; the reverse-DCF sign logic and solves; the point-in-time filing filter; the `/api/combined` cache.

**Missing, not defects (roadmap).** Options flow and positioning (G); strategies and payoffs (I); portfolio and risk analytics for options (I); composite signals and 5/10/20-day horizons (H, J); options historical data and backtests (F, J); higher-order Greeks; discrete dividends; surface arbitrage checks (E.1).

**Unverified.**
- Live SEC, yfinance and terminal endpoints were not contacted. Real-chain results use snapshots from 10 and 11 November 2026.
- The Cloudflare Access configuration and the terminal backend were not inspected.
- The 25-company backtest that the CLI cites is not in the repository.
- HTTP-level API behaviour was not exercised (`httpx` is not installed). The API findings are from the code and from calling the handlers directly.
- The surface findings replicate the endpoint's selection logic on cached chains; they are not an end-to-end HTTP run.
- Discrete dividends and American options with dividends were checked only qualitatively.
- The one-day RND result depends on a single snapshot with 741 rows in the 2027-01-15 chain; other snapshots were not checked for negative mass.

---

## M. GitHub issues

Issues were created in `adriandelicdesouza/options-pricing-model` (private repository; the account has admin permission). There were no existing issues or pull requests before this assessment. Each issue lists the category, the severity, the evidence with file and line references, the reproduction, acceptance criteria, and dependencies.

| # | Severity | Category | Title | URL |
|---|---|---|---|---|
| 1 | Critical | Probability Distributions | Risk-neutral density is not arbitrage-checked; invalid mass is clipped and silently renormalised | https://github.com/adriandelicdesouza/options-pricing-model/issues/1 |
| 2 | High | Probability Distributions | Risk-neutral density wings are extrapolated beyond quoted strikes without disclosure | https://github.com/adriandelicdesouza/options-pricing-model/issues/2 |
| 3 | High | Volatility Analytics | IV solver silently returns wrong volatilities when vega is near zero | https://github.com/adriandelicdesouza/options-pricing-model/issues/3 |
| 4 | High | Market Data | Quote handling accepts stale last trades as mid, crossed markets and very wide quotes | https://github.com/adriandelicdesouza/options-pricing-model/issues/4 |
| 5 | High | Volatility Analytics | Volatility surface uses an unbounded strike range, so penny quotes far from spot dominate | https://github.com/adriandelicdesouza/options-pricing-model/issues/5 |
| 6 | High | Probability Distributions | Combined endpoint defaults use a mis-specified correlation prior for per-year and WACC drivers | https://github.com/adriandelicdesouza/options-pricing-model/issues/6 |
| 7 | High | Testing | nd_geometry had no automated tests; golden tests now cover the DCF and density pipeline, coverage not re-measured | https://github.com/adriandelicdesouza/options-pricing-model/issues/7 |
| 8 | High | Backtesting | DCF belief distributions are poorly calibrated on the one company tested; the recommended width is unsupported | https://github.com/adriandelicdesouza/options-pricing-model/issues/8 |
| 9 | Medium | Numerical Stability | CRR binomial default of 300 steps has errors up to 0.009 against BSM and non-monotone convergence | https://github.com/adriandelicdesouza/options-pricing-model/issues/9 |
| 10 | Medium | Numerical Stability | WACC versus terminal-growth guard checks the wrong range and fails mid-sampling | https://github.com/adriandelicdesouza/options-pricing-model/issues/10 |
| 11 | Medium | Risk Management | quantile_profile passes the wrong correlation submatrix when the varied input is a risk event | https://github.com/adriandelicdesouza/options-pricing-model/issues/11 |
| 12 | Medium | Probability Distributions | Expected-move text presents risk-neutral one-sigma bands as outcome probabilities | https://github.com/adriandelicdesouza/options-pricing-model/issues/12 |
| 13 | Medium | Probability Distributions | Combined product and mixture mix a risk-neutral density with a subjective belief | https://github.com/adriandelicdesouza/options-pricing-model/issues/13 |
| 14 | Medium | Market Data | Dividend yield is never sourced; q defaults to zero silently | https://github.com/adriandelicdesouza/options-pricing-model/issues/14 |
| 15 | Medium | Security | Web inputs are not validated before reaching an internal URL and cache keys | https://github.com/adriandelicdesouza/options-pricing-model/issues/15 |
| 16 | Medium | Mathematical Correctness | Polytope documentation claims exactness for monotone models; the multi-output hull is not exact | https://github.com/adriandelicdesouza/options-pricing-model/issues/16 |
| 17 | Low | Performance | Combined endpoint runs about 34 seconds synchronously, including SEC downloads | https://github.com/adriandelicdesouza/options-pricing-model/issues/17 |
| 18 | Low | Pricing Accuracy | mispricing() uses opposite sign conventions for price gap and IV gap | https://github.com/adriandelicdesouza/options-pricing-model/issues/18 |
| 19 | Low | Numerical Stability | fd_greeks raises for 0 < vol < 0.0005 | https://github.com/adriandelicdesouza/options-pricing-model/issues/19 |
| 20 | Low | Architecture | Dead code, duplicated definitions and lint debt | https://github.com/adriandelicdesouza/options-pricing-model/issues/20 |
| 21 | Low | Architecture | SEC cache binaries are tracked and the cache path is working-directory relative | https://github.com/adriandelicdesouza/options-pricing-model/issues/21 |
| 22 | Low | Architecture | README and ROADMAP are stale; no methodology or specification in the repository | https://github.com/adriandelicdesouza/options-pricing-model/issues/22 |

**Not raised as issues.** Missing functionality (flow, strategies, portfolio, options backtests, higher-order Greeks, discrete dividends, surface arbitrage checks), the lack of a reference specification (covered by #22), and the unconfirmed concerns about stock-based compensation and the net-debt definition in section H. These are risks to be assessed, not substantiated defects.

---

## N. Recommended development roadmap

The order follows the findings. Tests come first, so each fix is locked in before behaviour changes.

**Phase 0: make the existing outputs trustworthy (blocking)**
1. Tests for `nd_geometry` (#7), including golden tests for the RND, DCF and reverse DCF. Every later fix depends on these.
2. RND validity (#1): report raw mass, negative mass and mean against forward; refuse or flag invalid densities; stop silent clipping.
3. Quote filter shared by the RND, surface and market table (#4). No stale or crossed mids.
4. Surface band and IV bounds (#5), and the IV solver's failure conditions (#3).
5. Correlation classification for the combined defaults (#6).

**Phase 1: correctness at the edges**
6. Wing extrapolation disclosure and caps (#2).
7. WACC feasibility before sampling (#10); the `quantile_profile` submatrix (#11).
8. Dividend yield sourced or explicitly flagged (#14).
9. Tree step count and error reporting (#9); FD Greeks at low vol (#19).
10. Input validation, cache bounds and rate limits (#15).

**Phase 2: validation and semantics**
11. Out-of-sample belief calibration with a committed basket (#8). Do not change the range width until this exists.
12. Define the estimand of the combined product and mixture, or drop the probability language (#13). Fix the risk-neutral wording on the price and surface pages (#12).
13. Correct the polytope documentation (#16).

**Phase 3: architecture and performance**
14. Single source of pricing math: remove the duplicated BSM and bisection in `option_combine.py`, and the duplicated cash-flow proxy in `backtest.py` (see K). Replace `sys.path` coupling with a declared dependency.
15. Background job or cheaper defaults for the combined view (#17).
16. Lint gate, removal of dead modules, and `.cache` untracking (#20, #21). Refresh README and ROADMAP and add a methodology document (#22).

**Phase 4: missing functionality, only after Phases 0 to 2**
17. Options data provenance (volume, open interest, quote timestamps, multiplier) before any flow analytics (G).
18. Strategies and payoffs, then options risk analytics, once the inputs are validated (I).
19. Signal validation over 5, 10 and 20 trading days with out-of-sample testing and costs, before any composite score is introduced (H, J).

---

## Appendix: verification artefacts

All verification scripts are in the session scratchpad (not in the repository), so they can be re-run:

- `/tmp/claude-1000/-home-user-options-pricing-model/3f66152e-8340-4a9f-9c93-52175bf9e417/scratchpad/v_pricing.py`: BSM vs quadrature, CRR convergence, Greeks vs finite differences.
- `/tmp/claude-1000/-home-user-options-pricing-model/3f66152e-8340-4a9f-9c93-52175bf9e417/scratchpad/v_edges.py` and `v_iv.py`: IV grid, edge cases, mispricing, smile.
- `/tmp/claude-1000/-home-user-options-pricing-model/3f66152e-8340-4a9f-9c93-52175bf9e417/scratchpad/v_rnd.py`, `v_rnd2.py`, `v_rnd3.py`: RND on synthetic chains and curvature sweep.
- `/tmp/claude-1000/-home-user-options-pricing-model/3f66152e-8340-4a9f-9c93-52175bf9e417/scratchpad/v_real.py`: RND on the cached real chains.
- `/tmp/claude-1000/-home-user-options-pricing-model/3f66152e-8340-4a9f-9c93-52175bf9e417/scratchpad/v_surface.py`: surface point selection on the cached chains.
- `/tmp/claude-1000/-home-user-options-pricing-model/3f66152e-8340-4a9f-9c93-52175bf9e417/scratchpad/v_nd1.py`, `v_nd2.py`, `v_nd3.py`: correlation classification, end-to-end NFLX runs, WACC guard, `quantile_profile`.
- `/tmp/claude-1000/-home-user-options-pricing-model/3f66152e-8340-4a9f-9c93-52175bf9e417/scratchpad/v_poly.py`: polytope exactness and monotonicity.
- `/tmp/claude-1000/-home-user-options-pricing-model/3f66152e-8340-4a9f-9c93-52175bf9e417/scratchpad/v_data.py`: quote handling, expiry substitution, URL construction.
- `/tmp/claude-1000/-home-user-options-pricing-model/3f66152e-8340-4a9f-9c93-52175bf9e417/scratchpad/v_bt.py` and `v_cal.py`: NFLX backtest and width sweep.
- `/tmp/claude-1000/-home-user-options-pricing-model/3f66152e-8340-4a9f-9c93-52175bf9e417/scratchpad/v_checks.py` and `v_dcf.py`: vega of wrong IVs, copula marginals, DCF hand check, reverse solves.
- `/tmp/claude-1000/-home-user-options-pricing-model/3f66152e-8340-4a9f-9c93-52175bf9e417/scratchpad/issues_def.py`: the issue text as created.

The Breeden-Litzenberger, BSM, and IV checks used scripts run with `/home/user/options-pricing-model/.venv/bin/python -I`. The repository's existing test suite was run unchanged (46 passed).
