# Projection design (Phase 4 plan, draft)

Status: design only. Nothing here is scored. No sealed block (runs 2-21, holdout 2026-08 onward) may be opened
by this work. New code must run against the frozen ledger rules in docs/RESEARCH.md.

## Goal
Produce a calibrated distribution of future EUR/USD log return at 15m, 1h, 4h and 1d horizons, conditioned only
on data available at bar close. Success is calibration and skill over baselines, not trade P&L.

## Target
- Forward log return over h bars (1, 4, 16, 96), as in research/labels.
- Quantile levels: 0.05, 0.10, 0.25, 0.50, 0.75, 0.90, 0.95, fitted separately per horizon.
- Direction probability P(up) is the 0-quantile crossing of zero, derived from the same model, so Stage 1 and
  Stage 3 are comparable on Brier and log loss.

## Features (causal)
- Stage 1 binary conditions (already in research/features.py): close vs EMA/SMA, slope over 5 bars, fast vs slow.
- Later stages add: realised volatility over several lookbacks, momentum, range position, session/time-of-day.
- Any feature requiring a regime label must compute it from past data only. Regime tags stay reporting-only.
- Causality test: altering bars after t must leave features at t unchanged (already in tests).

## Baselines (must beat, per horizon)
1. Random walk: zero median, Gaussian or Student-t with volatility from the training window.
2. GARCH(1,1) on 15m returns with a Student-t innovation, refit per run on the training block only.
3. Training base rate for direction (already used in Stage 1).

The random-walk baseline is the hard bar for Stage 3. A model that cannot beat it on pinball loss and CRPS at
a given horizon is reported as no skill there, not tuned until it does.

## Model
- Start with linear quantile regression on the causal features, one model per quantile.
- Then gradient-boosted quantile trees, only if linear fails to beat the baselines and only in a new frozen stage.
- Quantiles must be made monotone (sort or isotonic repair) before scoring.

## Metrics
- Pinball loss at each quantile level, averaged.
- CRPS from the quantile set (discretised).
- Coverage: fraction of realised returns inside each central interval against its nominal level; a reliability
  plot per quantile, mirroring the existing reliability bins.
- Direction Brier and log loss from P(up), for comparability with Stage 1.
- Beat rule: same as Stage 1 (beat both baselines on the reported metrics; 14 of 20 scored runs), decided
  before any new block is scored.

## Validation
- Same expanding-window walk-forward, 96-bar purge, sealed 6-month test blocks, run 1 warm-up.
- Each stage gets its own frozen config and hash. Changing a feature, quantile set, or model is a new stage.
- Multiple testing: the number of configurations tried in each stage is logged in the ledger. Stage 3 is
  judged on the frozen config only; exploratory grids are reported as exploratory.

## Implementation steps (no scoring until a stage is frozen)
1. research/quantiles.py: pinball loss, CRPS, monotone repair, coverage. Unit tests on synthetic data where the
   true distribution is known (should show coverage near nominal and pinball loss near the optimum).
2. research/baselines_dist.py: random walk and GARCH(1,1) quantiles per run, fitted on the training block only.
   Test that the fit never reads test rows.
3. research/stage3_linear.py: linear quantile regression on causal features, with a dry-run mode that reports
   fit diagnostics on training data only.
4. config/stage3_linear.json, freeze with `python -m research.run freeze`, then score run 2 onward once with
   the same ledger guard as Stage 1.
5. App: fan-chart overlay on the in-house canvas chart, read from the ledger's stored quantiles, no new
   third-party code.

## Open decisions for the owner
- Whether Stage 3 should be scored on the existing spine blocks, which Stage 1 and the setup Monte Carlo stages
  have already scored. See the note below.
- Whether options-implied distributions are added later as a benchmark (requires a data source; none in the repo).

## Note on block reuse
The sealed blocks are shared across stages. Stage 1 scored runs 2-21, and the setup Monte Carlo stages scored
additional sealed runs (for example 16 to 21). Each extra stage that reads a spent block weakens the
pre-registered 14 of 20 bar. Stage 3 should state up front which blocks it uses, and the owner should decide
whether new blocks (after 2026-07) are needed before it is scored.