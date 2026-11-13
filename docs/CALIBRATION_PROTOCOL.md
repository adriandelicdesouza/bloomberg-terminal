# Pre-registered calibration protocol (issues #8, #36, #45)

Decided before any new data is fetched, so the held-out results cannot be tuned after the fact.

## Status

- Code: `src/nd_geometry/calibration.py` (split, width choice, company-clustered bootstrap), tests in `tests/test_calibration_protocol.py`, runner `scripts/calibrate_belief_width.py`, basket `config/calibration_basket.json`.
- Data: **not fetched.** The SEC requires a contact in the User-Agent. The project's `http_get` refuses requests without one, and no contact has been supplied for this repository. The runner needs `ND_SEC_USER_AGENT='Name email'`, set by the owner.
- Results: none recorded. `docs/calibration/results.json` appears only after a run.

## Belief-width calibration (#8, #36)

1. Basket: `config/calibration_basket.json`, 30 large US non-financial filers. Sorted; even positions are development, odd positions are held-out.
2. On development only, sweep the range width over 0.5, 0.75, 1.0, 1.5, 2.0 and 3.0. Choose the smallest width whose central 80% band holds at least 80% of realised outcomes. If none does, keep the largest width and flag it.
3. Evaluate the chosen width once on held-out. Report coverage with a 95% interval from a bootstrap over companies.
4. The width in `src/nd_geometry` changes only if the held-out interval supports it. The xfail in `tests/nd_geometry/test_known_defects.py` is removed only when the held-out coverage is within 0.10 of 0.80.

**Why companies are resampled:** forecasts from one company overlap across horizons and origins, so resampling forecasts would overstate precision.

## Signal validation (#45)

Pre-registered signal: `sign(DCF p50 implied price / market price - 1)`. Positive means the DCF belief sits above the market. The signal is not composite and nothing else is tested.

- Horizons: 5, 10 and 20 trading days.
- Out-of-sample start: 2024-01-01. Before that date only the belief width is set (step 2 above), and nothing is selected on prices.
- Costs: 10 bps per side is a placeholder, not a measured cost. Results are reported at 0 and at 10 bps.
- Prices: daily closes for the same basket, via `nd_geometry.prices.fetch_prices` (split-adjusted), cached under `data/raw/prices/` (gitignored).
- Output: `score_signal` from `src/options_platform/signals/validation.py`, per horizon.

## What counts as a result

A positive held-out signal result means the signal's cost-adjusted mean return is positive with a confidence interval that excludes zero. The protocol does not claim that DCF beliefs forecast prices; `price_check` in `nd_geometry/backtest.py` describes the relationship, it does not calibrate it.
