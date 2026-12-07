# Research method

## Question
Are indicator-based probability forecasts of EUR/USD direction (later, full return distributions) calibrated and better
than naive baselines, out of sample, across different market conditions?

## Pipeline
1. Features (`research/features.py`): binary conditions built only from data up to bar t: close vs EMA/SMA, EMA/SMA rising over 5 bars, fast vs slow averages. Warm-up rows are NaN.
2. Labels: forward log return over 15m, 1h, 4h, 1d (1, 4, 16, 96 bars). Labels spanning a gap or weekend are dropped; zero returns are excluded from direction labels.
3. Success meters (`research/meters.py`): P(up | condition true) and P(up | condition false) per condition, smoothed toward the base rate.
4. Confluence: logistic regression combining all conditions into one P(up), fixed regularisation (C from config), fit once per run.
5. Metrics: Brier, log loss, reliability bins and ECE. Baselines: training base rate and random walk (p = 0.5).

## Validation
- Expanding-window walk-forward (`research/walkforward.py`): 21 runs from Jan 2016. Run 1 trains on 1 month and tests the next 6; each later run trains on everything before its test block. Run 1 is warm-up and not counted; runs 2-21 are scored. Final holdout: 2026-08 onward, untouched.
- Purge: 96 bars between training end and test start; test rows whose label would reach past the block end are dropped.
- A run "beats" a horizon only if the model beats both baselines on both Brier and log loss. Pre-registered bar: at least 14 of 20 scored runs.
- Diversity: 12 environments (1 week to 12 months, varied regimes) are breakdown windows inside the spine test blocks, scored as breakdowns, never as extra independent tests. Regime tags are for reporting only.

## Ledger discipline (`research/ledger.py`, `ledger/runs.jsonl`)
1. `python -m research.run freeze --config config/stageN.json` records the config hash. Any change to the config means a new hash and a new stage.
2. `python -m research.run score --config ... --runs 2-21` refuses to run unless frozen, unless the data covers the run, and unless the block is unspent. Scored blocks are spent and are never re-tuned.
3. `python -m research.run report --config ...` prints beats counts per horizon against the 14/20 bar.

## Test evidence so far (synthetic data only)
- Features are causal (altering the future leaves past features identical).
- Random walk: mean Brier skill is negative at every horizon (about -0.004 at 15m to -0.049 at 1d over 8 seeds).
- Trending series: positive skill detected at 1h in nearly all runs.
