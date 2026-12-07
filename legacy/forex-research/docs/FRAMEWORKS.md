# Confluence suite: research frameworks

Status: design only. Nothing here has been run on real data. The EUR/USD holdout backfill is still
running (see docs/ROADMAP.md), and fetching other symbols now would compete with it for the throttled
Dukascopy feed. Each framework becomes a stage or config only when it is written, pre-registered and
frozen (docs/RESEARCH.md ledger rules apply to all of them).

## What the suite can and cannot claim
- It measures **calibration and skill against baselines** out of sample. It does not claim a method
  "reliably" projects a distribution until a framework clears its bar on sealed blocks. The bar is the
  default expectation: most candidate signals will fail, and a null result is a valid output.
- **Public data limits.** We have EUR/USD BID 1-minute candles (plus the tick files Dukascopy publishes,
  to be verified). We do not have an exchange order book, client order flow, positioning, or sentiment
  feeds. Anything in those categories is a proxy until an external source is added and documented.

## Data inventory and gaps
| Input | Have | Source to add | Notes |
|---|---|---|---|
| EUR/USD 1m BID candles | yes | Dukascopy | store: 15m Parquet |
| Other FX majors and crosses (GBP/USD, USD/JPY, USD/CHF, AUD/USD, EUR/GBP, EUR/JPY) | no | Dukascopy datafeed, same format | needs `fxdata` parameterised by symbol |
| Gold (XAU/USD), index CFDs | no | Dukascopy | risk sentiment and macro proxies |
| EUR/USD tick files (bid/ask prices and volumes) | no | Dukascopy `_ticks.bi5` | verify the format on one file before use |
| Government bond yields (US, DE, UK, JP 2y/10y) | no | FRED or a central bank | rate-differential bias, daily frequency |
| Economic calendar (timestamps, impact) | no | a calendar feed | event-window volatility; needs a documented source |
| Positioning (CFTC COT, weekly) | no | CFTC public data | sentiment, slow, low frequency |

Every new source needs: a documented URL, a local cache with an "as of" timestamp, causal alignment
(a value is usable only after its publication time), and a test that alignment is causal.

## Framework catalogue

Each framework lists: question, inputs, target, baseline, and the output the suite reports.
Common rules: causal features only (value at t uses data up to t), expanding walk-forward with purge
and sealed 6-month test blocks, Brier/log loss/pinball/CRPS against baselines, pre-registered bar.

### F1. SMA/EMA confluence (stage 1, existing)
- Question: do EMA/SMA state conditions predict direction and calibrated P(up)?
- Target: sign of forward log return at 15m, 1h, 4h, 1d.
- Baselines: base rate, random walk. Status: configured, unfrozen.

### F2. Regime-conditional SMA/EMA (drafted: docs/REGIME.md)
- Question: does F1 skill depend on trend, range, or volatility state?
- Target: as F1, per regime cell. Cells: 4 horizons x 4 regimes, Bonferroni-corrected.

### F3. Volatility forecasting (new)
- Question: can past realised volatility at several time scales forecast the size of the next move?
- Inputs: realised vol at 1h, 4h, 1d (HAR-style: daily, weekly, monthly averages of squared returns).
- Target: log of realised absolute return over the horizon.
- Baselines: EWMA volatility (lambda 0.94); trailing sample vol. Output: vol forecast skill (QLIKE loss).
- Why it matters: direction is weakly predictable, but size clustering is well documented. A useful
  volatility forecast sizes a distribution even if direction is a coin flip.

### F4. Calendar and session volatility (new)
- Question: do scheduled events and session opens (London 08:00, New York 13:00/08:00 UTC) explain
  vol bursts beyond F3?
- Inputs: session indicator, event-window flag (once a calendar source exists).
- Target: as F3. Baseline: F3. Measures incremental skill, not standalone skill.

### F5. Cross-asset lead-lag and bias (new)
- Question: do other pairs lead EUR/USD in direction at short horizons, and does a USD-strength
  composite carry information about EUR/USD bias?
- Inputs: returns of GBP/USD, USD/JPY, USD/CHF, AUD/USD, gold, indices at lags 1 to 16 bars. A
  USD-index proxy built from the majors (geometric weighted average, weights fixed before testing).
- Target: EUR/USD forward direction at 1h, 4h, 1d.
- Controls: same-bar contemporaneous correlation is excluded (not tradeable). Lagged information only.
- Baselines: F1 and random walk. Output: incremental log loss over F1.

### F6. Sentiment and risk-on/off (new)
- Question: does a risk sentiment composite (AUD/JPY, index returns, gold, JPY and CHF strength) carry
  directional information for EUR/USD beyond F5?
- Inputs: composite of safe-haven and risk-currency returns. Positioning (COT) only after a source is added.
- Target: direction at 1d (sentiment is slow). Baseline: F5.
- Caveat: a composite can be made to look good after the fact; weights and sign are fixed before testing.

### F7. Rate differential and bias (new, needs bond data)
- Question: does the 2y yield spread (US minus DE) predict medium-horizon EUR/USD direction?
- Inputs: daily yield spreads, lagged to publication time.
- Target: direction at 1d and daily-to-weekly horizons (not in stage 1's horizon set; new stage).

### F8. Order flow proxies (new; see the order-flow tool below)
- Question: do volume and tick-level activity measures predict short-horizon direction or volatility?
- Inputs: candle volume (tick count on Dukascopy, not traded volume), and bid/ask volume from tick
  files once verified. Signed volume only if tick data gives a trustworthy aggressor side.
- Target: 15m and 1h direction, and 15m volatility. Baselines: F1, F3.

### F9. Distribution projection (later stage, per SPEC Phase 3)
- Question: does a quantile model of forward return, built from F1 to F8 features, produce calibrated
  intervals?
- Target: quantiles at 0.05, 0.25, 0.5, 0.75, 0.95. Scores: pinball loss and CRPS against a random-walk
  distribution, and interval coverage against nominal.
- Only after the directional frameworks have a frozen result. A distribution model built on
  unvalidated features would just be a more complicated version of the same unvalidated claim.

## Order-flow tool

### What it can see
Only data that is in the store. Candle volume and tick counts are aggregates of trades and quotes. They
say where activity occurred, not which side aggressed or where resting orders sat.

### Proposed tool: `research/orderflow.py` (design)
1. **Candidate levels, causal.** Prior day high/low/close, prior week high/low, the day's open, session
   VWAP to date, round numbers (every 0.0050 and 0.0100), and swing highs/lows from a fixed fractal rule.
   Each level is known before the bar it is tested against.
2. **Volume profile (proxy).** Volume by price bucket over a trailing window (say 5 days). Point of
   control and high-volume nodes are candidate levels. Causal: uses only the trailing window.
3. **Reaction statistics.** For each candidate level and each new bar that touches it: did the price
   hold (bounce, closing back on the same side), break (close through the level), or stall? Measure the
   forward return after the touch at 15m and 1h.
4. **Controls.** The same statistics for random price levels with the same spacing, so a level only
   counts if it beats a control with no structure.
5. **Projection output.** For a current level, a P(hold) and forward distribution of returns, with the
   sample size and the control comparison shown next to it. A level with no measured edge is shown as no edge.

### What it cannot do
- It cannot see resting orders, stop clusters, or the order book. "Where orders will be executed" is
  therefore inferred from price-level structure and tested as "do these levels produce reactions?", not
  observed.
- It cannot separate buyers from sellers from candle volume alone. Signed-flow claims need a verified
  tick-level aggressor field.
- A precise level is not a precise forecast. The tool reports reaction frequencies and intervals, not
  point predictions.

## Build order (proposed)
1. Parameterise `fxdata` by symbol and add GBP/USD, USD/JPY, USD/CHF, AUD/USD, XAU/USD (F5, F6 inputs).
2. Verify the Dukascopy tick file format on one sample, then decide whether F8 can use bid/ask volume.
3. Build F3 (volatility) and F4 (session) first: they need only EUR/USD, and they test a claim with
   high prior support.
4. Build the order-flow levels tool with its control set (no data beyond EUR/USD candles).
5. F5 and F6 once the cross-asset data is stored and causal alignment is tested.
6. F7 once a rates source is documented. F9 last.

Each step is its own commit, with tests (causality, controls, no lookahead), and each framework is
registered in the ledger before any scoring.
