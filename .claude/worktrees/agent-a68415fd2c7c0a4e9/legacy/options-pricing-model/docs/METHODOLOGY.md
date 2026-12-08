# Methodology and known limits

This describes what the code computes, what each number means, and where the method is weak. It is the reference for the `/combined` view and for the option-side pricing pages. Issue numbers in brackets refer to the open issue list.

## 1. Option-implied (risk-neutral) density

Source: `src/nd_geometry/option_combine.py`, `option_density`.

1. Quotes are converted to call prices. Calls at or above spot are used directly. Puts below spot are converted with put-call parity.
2. Each call price is inverted to an implied vol by the shared solver (`options_platform.pricing.implied_vol.solve_implied_vol`, the only IV solver used). The solver returns no value when vega is below `MIN_VEGA` (1e-4) or the model price at the root misses the quote by more than 1e-8, and such strikes are dropped. Strikes whose vol falls outside 5% to 250% are also dropped. The rejection of low-vega quotes replaced an older bisection that returned a value there [#39].
3. A quadratic in log-moneyness is fitted to the implied vols. One robust pass drops quotes more than three robust standard deviations from the first fit.
4. The fitted call curve is evaluated on a grid from 0.5 times the lowest usable strike to 1.5 times the highest. The density is the discounted second derivative with respect to strike: `e^{rT} d2C/dK2` (Breeden-Litzenberger).
5. The signed integral of that density is recorded as the **raw mass**. A consistent, arbitrage-free smile gives a raw mass of 1. Negative values are clipped to zero and the result is normalised.

Diagnostics returned with every density, with the tolerance that triggers a warning:

| Diagnostic | Meaning | Warning when |
|---|---|---|
| `raw_mass` | Signed integral before clipping. Deviation from 1 means the smile is not arbitrage-consistent. | off 1 by more than 0.01 |
| `negative_mass_share` | Negative part as a share of positive part. | above 0.5% |
| `mean_forward_error` | Mean of the returned density over the forward, minus 1. This catches discounting errors that the normalisation hides. | beyond 1% |
| `mass_below_quotes`, `mass_above_quotes` | Normalised probability outside the usable quoted strikes. It is model extrapolation, not market data. | beyond 5% in total |

Results outside a tolerance are still returned, but carry warnings in the payload and on the page. They are not presented as clean probabilities [#1, #2]. The clipped density is kept as `density` for compatibility; `clipped` is True whenever any grid point was clipped, and `raw_density` holds the unclipped values [#29]. Invalid smiles are labelled through `valid` and `invalid_reasons`; `combine()` still reads `density`, so an invalid smile is labelled, not refused [#29].

**Wing cap [#31].** Each wing (below the lowest usable strike, and above the highest) may carry at most 5% of normalised mass (`WING_MASS_CAP`, per wing, so up to 10% in total). A wing above the cap is cut back to the quoted strikes on that wing, the density is renormalised, and the removed mass is reported as `mass_removed_by_cap` with the wing named in `capped_wings`. The separate 5% warning on `mass_below_quotes + mass_above_quotes` (above) still applies, so a smile can trigger the warning without the cap, or be capped and still carry a warning.

Golden checks: a flat-vol lognormal is recovered with an L1 error below 1e-3, and its quantiles agree within 0.1% (`tests/test_nd_option_density.py`).

**Interpretation.** These are risk-neutral quantities. They are not forecasts of realised prices. Drift and skew are part of the market's view of the distribution, not of the stock's expected return [#12].

## 2. Quote acceptance

Source: `src/options_platform/data/quotes.py`. One rule is shared by the market table, the volatility surface and the density.

A mid is used only when the quote is two-sided, uncrossed (bid not above ask), has a spread of at most 50% of the mid, and the mid is not below intrinsic value. A last trade is never substituted for a mid. It is shown as a separate, labelled field [#4].

The surface additionally keeps only strikes within 0.6 to 1.6 times spot, mids of at least 0.05, and solved vols between 2% and 200%. Every drop is counted by reason on the page [#5].

Implied vol solves are refused when the price is insensitive to vol (|vega| below 1e-4) or when the root does not reproduce the market price to 1e-8. A spurious vol is never returned in place of an error [#3].

## 3. DCF belief density

Source: `src/nd_geometry/dcf.py`, `filings.py`, `correlation.py`, `density.py`.

**Cash flows.** Revenue is built top-down (growth that fades linearly to a long-run rate) or from segments. Each forecast year has EBIT margin, tax, capex, D&A, working capital and other reinvestment. Mid-year discounting is used, tax applies only to positive EBIT, and the terminal value is discounted with the final-year timing.

**Ranges.** Each driver's low, base and high come from filed history where it is available (`make_range`). Otherwise a documented default applies. The source of every range (filings, default or override) is recorded with it.

**WACC.** WACC is either a single input or built from risk-free rate, equity beta, equity risk premium, cost of debt and debt weight. With a built WACC, the lowest reachable WACC is computed exactly over the corners of the part ranges and checked against the terminal growth range before any sampling. An infeasible setup fails with the drivers named [#10].

**Dependence.** Drivers are sampled through a Gaussian copula. Each driver keeps its own marginal belief. Priors are assigned by explicit driver class: demand drivers correlate with each other and with `ebit_margin` only (the code's "margin"; `tax_rate`, `nwc_pct` and `other_reinvest_pct` are not included) [#30], margin inputs correlate within a year (for example capex with D&A), and the rate prior applies to the risk-free rate (or to WACC when it is a single input). WACC building blocks are otherwise independent of revenue drivers [#6]. The numeric prior values (0.30, 0.60, -0.20, 0.25) are unsourced judgement, not calibrated to any data set [#30]. `historical_correlation` shrinks them toward the filed history.

**Output.** The belief density is the sampled distribution of implied price per share. Percentiles and P(at or above market) are read from it. The reverse-DCF view reports which input shifts would make the market price consistent with the model.

## 4. Combined view

Source: `src/nd_geometry/option_combine.py`, `combine`; `src/options_platform/combined.py`.

Both densities are put on today's scale. The option density is multiplied by `e^{-(r-q)T}`. This is an assumption: it treats the option market's price at expiry as a spot-equivalent value today.

Three objects are reported:

- **Product** `p_dcf * p_opt`, normalised. It is a heuristic agreement score. It multiplies a risk-neutral density by a subjective belief, so its probabilities have no defined estimand [#13].
- **Mixture** `0.5 p_dcf + 0.5 p_opt`. It is always defined and is reported alongside the product.
- **Overlap.** The scale-free coefficient `∫pq / sqrt(∫p² ∫q²)` lies in [0, 1]. Below 0.01 the product is not normalised. Below 0.10 it is normalised and flagged as a thin overlap. The raw integral is not used for thresholds, because it scales with the spread of the densities [#13].

## 5. Known limits

These are open. Each is tracked as an issue.

- **Backtest calibration [#8].** On the NFLX fixture the 80% belief band contains about 44% of realised outcomes. The recommended width multiplier is not supported by the repository's evidence, and the calibration sample overlaps the evaluation sample. Treat belief bands as too narrow until this is resolved.
- **Dividends [#14].** `q` is the trailing 12-month cash dividend divided by spot, from yfinance history, and is stated in every response with its source. It is a proxy: it misses special dividends and changes in the payout. `q` is assumed to be 0 only when no dividend history is available, and the response says so.
- **Multi-output hull [#16].** The corner-image hull of a monotone model is exact for each single output. For two or more outputs it is an inner approximation.
- **Latency [#17].** The cold combined run was about 34 seconds offline, almost all of it in the support-point search, which scales with the number of directions; the draw count barely matters. The default is now 100 directions for the two belief densities (`DEFAULT_DIRECTIONS`, `/api/combined?directions=`, 20 to 300), and the hull keeps its historical 200 (`HULL_DIRECTIONS`). Measured on the committed NFLX facts (draws 500 and 3000), the DCF price quantiles, the probability at or above market and the feasible price interval at 100 directions equal those at 300 to within the tested tolerance of 1% (test: `tests/test_combined_cheap_defaults.py`); the cold run takes about 18 seconds instead of 34. The hull report is unchanged. Hull volume is not stable across direction counts (it is an inner approximation), so it is not claimed to be within a tolerance of any other setting. Any request still running after 2 seconds gets 202 with `status: "running"` and a key, and the page polls the same URL. Jobs are held in memory and are lost on restart.
- **Binomial default [#9, #33].** The default is now 1001 CRR steps (`DEFAULT_TREE_STEPS`). At the old 300 steps the European error against BSM reached 0.022 on the vol 10% to 50% grid, above the 0.01 tolerance. At 1001 steps the worst error on that grid is 0.0059. The 0.01 tolerance is a measured property of that grid, not a bound: above about 50% vol it is only just met (about 0.010 at 100% vol). Convergence is not monotone. The page reports a rough tree-error estimate from doubling the steps, a guide and not a bound, and a Leisen-Reimer value as a smoother check on the early-exercise premium. Default-step American prices differ slightly from the 300-step values; explicit `steps` requests are unchanged.
- **Access control [#15, #35].** The application has no authentication in code. It has a per-client rate limit on `/api/*`. The client is the socket peer, or the `CF-Connecting-IP` address when the peer is listed in `OPTIONS_TRUSTED_PROXIES` (empty by default). The site is expected to sit behind Cloudflare Access. That configuration is outside this repository and has not been verified here.
- **American tree at very low vol [#34].** Below about 0.1% vol the CRR tree cannot give a probability in (0, 1) at the requested step count. The price is then computed at `AMERICAN_VOL_FLOOR` (1%), or at the rate-based minimum if that is larger, and flagged. The result is the price at the floor vol, not at the requested vol.
- **Sample size.** Results are computed for one ticker at a time. No cross-sectional claims about the method's accuracy are made.
