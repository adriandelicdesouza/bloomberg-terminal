# Pre-registered calibration protocol (issues #8, #36, #45)

Decided before any new data is fetched, so the held-out results cannot be tuned after the fact.

## Status

- Code: `src/nd_geometry/calibration.py` (split, width choice, company-clustered bootstrap), tests in `tests/test_calibration_protocol.py`, runner `scripts/calibrate_belief_width.py`, basket `config/calibration_basket.json`.
- Data: fetched 2026-11-13 with the owner's approval; the contact is passed through `ND_SEC_USER_AGENT` per run and is
  not stored in the repository. SEC facts are cached in `data/raw/sec/`, daily closes in `data/raw/prices/` (gitignored).
- Results: `docs/calibration/results.json` (width) and `docs/calibration/signal.json` (signal); summary at the end of
  this document.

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

## Results (run 2026-11-13, protocol unchanged)

Width calibration (30 tickers, 15 development, 15 held-out; GOOGL, IBM, JNJ and XOM produced no usable forecasts):

- Development coverage of the central 80% band rose with width but never reached 80%: 0.26 at 0.5, 0.41 at 1.0,
  0.57 at 2.0, 0.67 at 3.0. Per the protocol the largest width (3.0) was kept and flagged.
- Held-out coverage at width 3.0: 0.65 (95% interval 0.55 to 0.74, 1,078 forecasts, company-clustered bootstrap).
  The target is 0.80, so the bands are still too narrow even at the widest setting. The xfail in
  `tests/nd_geometry/test_known_defects.py` stays, and the width in `src/nd_geometry` does not change.

Signal validation (`scripts/validate_signal.py`, signal `sign(DCF p50 / market - 1)`, entry at the next close after the
filing date, scored from 2024-01-01):

| Horizon | Trades | Companies | Hit rate | Mean gross return | 95% interval, after 10 bps per side |
|---|---|---|---|---|---|
| 5 days | 83 | 28 | 0.52 | +0.13% | -0.90% to +0.76% |
| 10 days | 81 | 28 | 0.51 | -0.86% | -2.95% to +0.29% |
| 20 days | 81 | 28 | 0.57 | +0.45% | -0.86% to +1.38% |

Every interval includes zero: there is no evidence that the signal earns anything. It is also nearly one-sided:
74 of the 83 out-of-sample signals are short, because the DCF median sits far below the market price for almost
every company and date. A signal that says "overvalued" almost always carries the market's direction, not
information about it. This is a descriptive result on 28 companies and about 2.5 years, not a general statement
about DCF.
