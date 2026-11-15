# forex-research (EUR/USD indicator and probability research suite)

Research suite, not a trading simulator. Measures how well indicators and their confluence
predict EUR/USD price distributions. No P&L, no execution.

## Data
- Dukascopy BID 1-minute candles (daily UTC files), 2016 onward, resampled to 15m, stored as monthly Parquet in data/m15.
- Raw day files cached in data/raw (days older than 3 days are final).
- Jobs (user systemd timers): live pull every 15 min while FX open, daily pull 02:37 Toronto, weekly reconcile Sun 04:13,
  health every 5 min, backup 03:41 (14 kept in ~/forex-backups).

## Serving
- uvicorn on :8090 (LAN plain HTTP). WAN: forex.delicsouza.com via cloudflared (landing-page tunnel) behind Cloudflare Access ("authorized email" policy).

## Phases
1. Charts: candles, timeframes 15m/1h/4h/1d, EMA/SMA overlays. (built)
2. Indicator "success meters": per-condition out-of-sample hit probability; confluence combiner.
3. Probability distributions of future return at 15m/1h/4h/1d horizons (logistic/quantile regression first).

## Evaluation
- Calibration over wins: Brier, log loss, pinball loss, CRPS, reliability diagrams. Baselines: base rate and random walk.
- No lookahead; features use data available at bar close; purge 96 bars (1 day) at train/test boundary.
- Expanding-window walk-forward, 6-month sealed test blocks after each training block, about 20 scored runs from 2016 to 2026-07; final holdout 2026-08 onward untouched.
- Pre-registered bar: beat both baselines on log loss and Brier in at least 14 of 20 scored runs.
- Freeze rules/params before each test block; spent blocks are logged in ledger/ and never re-tuned.
- 12 diversity environments (1 week to 12 months, varied regimes) are breakdown windows inside spine test blocks, scored as breakdowns only.
- Regime tags are for reporting only, never features (unless computed causally from past data).

## Data provenance and dependencies
- All market data comes from Dukascopy and is stored locally. Nothing is sourced from TradingView or any other charting or data vendor.
- The chart is an in-house canvas renderer (`app/static/chart.js`). The frontend has zero third-party code: no TradingView library, no CDN, no external requests from the page.
- Python dependencies only: FastAPI, uvicorn, pandas, numpy, pyarrow, scikit-learn (research), pytest/httpx (tests).
- The one external runtime dependency is the Dukascopy datafeed, used only by the pull jobs; if it is unavailable, charts and research keep working from the local store.
