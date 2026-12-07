# Regime research: SMA/EMA projections across forex move types

Status: draft design, pre-registered before any real-data analysis. Not frozen. Lives in a new stage
(`config/stage2-regime.json`, to be written and frozen separately); stage 1 is untouched.

## Question
Do SMA/EMA-based conditions give calibrated, better-than-baseline projections of EUR/USD returns when
the market is in different regimes (trending up, trending down, ranging; high vs low volatility)? In
particular: are the projections useful in trends, in ranges, and during volatility bursts, or only in one?

## Move types (what a "move" means here)
- **Trend continuation**: price is trending and the averages agree with the direction.
- **Pullback in trend**: trend, but price has stretched away from the fast average.
- **Range / mean reversion**: no net progress; price oscillates around the averages.
- **Volatility expansion**: vol in the top of its trailing range; the sign of the move is the question.

Operational tags come from `research/regimes.py` (causal, close-only):
- `er` = efficiency ratio over 20 bars (|net move| / path length). `er >= 0.30` = trending, else range.
- `direction` = sign(EMA20 - SMA200). Trend is "up" or "down" from this sign.
- `vol_pct` = realised 96-bar vol, ranked within the trailing 2000 bars (about 3 months). High = above 0.5.

## Hypotheses (pre-registered)
- **H1** (trend): in `trend_up` / `trend_down`, the SMA/EMA condition set predicts the sign of the next move better than the base rate and random walk, at 1h, 4h and 1d.
- **H2** (range): in `range`, the same conditions predict the move *against* the recent average (mean reversion) at 15m and 1h, and the model does not beat baselines at 1d.
- **H3** (volatility): high-vol regimes produce larger |return| than low-vol regimes; the directional model's skill is not required to be higher there, but its calibration is reported separately.
- **H0** (null, default expectation): no regime-conditional skill once the 14/20 bar is applied per regime. A null result is a valid outcome and will be reported as such.

## Projections
Each projection is P(up) for the forward log return at each horizon (15m, 1h, 4h, 1d), from the same
logistic confluence as stage 1, fitted per regime or with regime interactions (decided before freeze).
Magnitude (|return| quantiles by regime, for H3) is reported as descriptive output in stage 2; it is
not scored in stage 2.

## Evaluation (same discipline as stage 1)
- Expanding-window walk-forward, the same 21 runs, purge 96 bars, sealed 6-month test blocks.
- Metrics and baselines as in `docs/RESEARCH.md` (Brier, log loss, base rate, random walk).
- Per regime, a run "beats" only if it beats both baselines on both metrics, computed on the test
  rows of that regime. Regime buckets with fewer than 200 test rows are reported as skipped, not as wins.
- Bar: the stage 1 bar, applied to each horizon and regime. Multiple testing: 4 horizons x 4 regimes
  = 16 cells; a cell's result is only treated as evidence if it clears the bar *and* the H0-adjusted
  threshold (Bonferroni over 16 cells, so p < 0.05/16 on a binomial test of beats versus 50%).
- Regime tags are never fitted on test data and never chosen after seeing results.

## Ledger rules
1. Freeze `config/stage2-regime.json` before any scoring. Its regime definitions and thresholds are the
   constants above, and changing them makes a new stage.
2. Stage 2 scores use the same 2-21 runs. Stage 1 and stage 2 spend blocks independently; a block
   scored in stage 1 is still a valid test for stage 2 only if the config changes are declared up front.
   Decision: stage 2 may only be scored after stage 1 is scored, so it cannot select blocks.
3. No real-data exploration of regime-conditional results before freeze. Exploration on the real
   data is itself a multiple-testing risk, so this rule is strict.

## Checks done so far (synthetic data only)
- Regime tags are causal (`tests/test_regimes.py`): changing future prices leaves past tags unchanged.
- Efficiency ratio is 1 on a pure trend; warm-up bars are untagged; a drifting random walk is tagged
  `trend_up` most of the time.

## Limits and what would change the design
- Regime cut-offs (0.30, 2000 bars, the 20/200 pair) are fixed by pre-registration, not optimised. A
  different choice is a different stage, not a tuning step.
- Costs and execution are out of scope (the suite measures probability calibration, not P&L). A
  significant regime edge in calibration may still be too small to trade after spread.
- Dukascopy is a single BID feed; the regime and projection results apply to that feed only.

## Next steps
1. Review this design (owner).
2. Write `config/stage2-regime.json` referencing the constants above; `freeze` after stage 1 is scored.
3. Add a regime-breakdown path to `research/walkforward.py` (test rows grouped by regime tag).
4. Score once stage 1 and the data audit are complete.
