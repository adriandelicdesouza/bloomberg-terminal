# Confluence signals: method and calibration status

The Signals page scores each name on five families of evidence, combines them into one score and
gives a verdict. This page records how each part is calibrated. **No backtest in this repository
validates any of the numbers below.** They are hand-set screening choices. Treat the verdicts as a
way to sort names for further work, not as forecasts. (Issue #21.)

One implementation scores every row: `backend/signals_engine.py` `score_row()`. The signal job uses
it, and so do the sliders on the page through `POST /api/signals/rescore`. The browser no longer
re-scores anything (issue #12).

The valuation family computes no DCF of its own (D8, issue #63). Each draw of the belief model is
valued by `erp_engine` through `nd_geometry.valuator.EngineValuator` (`trace=False`). The signal row
reads the belief mean and sd of those per-share values, and the base-case value, from that path.

## Families

| Family | Inputs | How the z-score is formed | Calibration status |
|---|---|---|---|
| Valuation (DCF) | Valuation-engine belief distribution (mean, sd) vs price | `(mean - price) / (sd x widen)`, clipped to +/-3, then multiplied by data confidence (1, or 0.5 for flagged data). Left out for banks, insurers, brokers and loss-makers. | `widen` = 2.5 is hand-set: filing-based belief bands looked too narrow when inspected by eye. It is not the result of a coverage backtest. The 0.5 confidence factor is hand-set. |
| Relative value | P/S and P/E regressed on growth, margin, ROE and beta across the universe | Leave-one-out residual z, averaged over the valid regressions | A regression counts only if it explains enough of the cross-section (see the diagnostics card). The inclusion rule is hand-set. |
| Momentum | 12-1 month return, 6-month trend t-statistic, 1-year CAPM alpha t-statistic | Mean of the cross-sectional z of 12-1 momentum, `trend_t / 2` and `alpha_t`, each clipped | The `/ 2` scaling of the trend t-statistic is hand-set. |
| Analyst | Street target upside and recommendation | Cross-sectional z, averaged | Analyst inputs are as published; no calibration. |
| Reversion | Distance from the 200-day regression mean | `-dev_z`, multiplied by 1 when abs(z) > 1, otherwise by 0.35 | The gate (1.0) and damping (0.35) are hand-set. |

## Combination and verdict

| Setting | Default | Status |
|---|---|---|
| Family weights | valuation 0.30, relative 0.25, momentum 0.20, analyst 0.10, reversion 0.15 | Hand-set |
| z clip | +/-3 | Hand-set |
| Agreement threshold (`thr`) | 0.5 | Hand-set |
| Families that must agree (`min_agree`) | 3 | Hand-set |
| Mispricing flag | DCF and relative value both beyond +/-1 in the same direction, and momentum not strongly against (product > -1) | Hand-set |

Verdicts: LONG CANDIDATE / AVOID / TRIM when abs(score) >= `thr` and at least `min_agree` families agree in sign
beyond `thr`; LEAN LONG / LEAN SHORT when only the score clears `thr`; NEUTRAL otherwise; NO DATA without
families. Unit tests in `tests/test_signals_and_audit.py` pin each branch.

## What would validate it

A walk-forward test over several years of month-end universes: score each name with the data available at
the time, then compare later returns by verdict bucket, and check that the DCF belief bands contain the
later price at their stated rate. `backend/vendor/nd_geometry/backtest.py` has the belief-band
coverage part, but nothing in the application runs it, and the repository stores no point-in-time
filings or prices to run it on. Until that exists, the page labels its calibration as unvalidated.
