# Belief band coverage out of sample (issue #67)

Carried from options-pricing-model #51 (held-out 80% band covered 65% against an 80% target).
Reproducible study: `scripts/research/band_coverage_study.py`. Raw output:
`docs/research/band-coverage/results.json` (includes the SHA-256 of every SEC cache file used).

## Setup

- Basket and pre-registered protocol: `legacy/options-pricing-model/config/calibration_basket.json`
  and `CALIBRATION_PROTOCOL.md` (unchanged). Development = even positions of the sorted tickers,
  held-out = odd positions. Horizons 1-3 years, 3000 draws, widths 0.5-3.0.
- Geometry: current `main` (includes #60, the `EngineValuator` path). Offline run from a cached copy of
  the SEC companyfacts bodies (31 files); no network. Runtime about 2.5 minutes on 4 workers.
- Metric: share of realised outcomes inside the central 80% band (PIT in [0.1, 0.9]); company-clustered
  bootstrap 95% CI, as in the protocol.

## Findings (verified)

1. **Reproduced.** Held-out 80% coverage at the pre-registered width 3.0 is **64.9%** (95% CI 54.8-74.3%),
   against 65.0% (CI 54.7-74.5%) in the legacy run. The development sweep also matches
   (27.3 / 35.7 / 42.3 / 53.5 / 60.4 / 68.4% at widths 0.5 / 0.75 / 1 / 1.5 / 2 / 3). No width in the
   pre-registered grid reaches 80% on development, so the protocol's target is not met.
2. **#60 does not change these numbers.** `backtest_company` forecasts revenue, EBIT and a cash-flow
   proxy through `project()` in `dcf.py`, not through `EngineValuator`. A check that patches
   `EngineValuator.value` to fail completed the backtest on three held-out companies (ADBE, AMZN, COST).
   Coverage of the belief bands is therefore independent of the engine. It is also not a measure of the
   per-share fair-value band, which has no realised fair value to test against.
3. **The shortfall is concentrated in revenue, and it is biased upward.** Held-out, width 3.0:

   | metric | h | n | 80% cov. | mean PIT | below P10 | above P90 |
   |---|---|---|---|---|---|---|
   | revenue | 1 | 140 | 60% | 0.53 | 28% | 12% |
   | revenue | 2 | 130 | 49% | 0.47 | 28% | 24% |
   | revenue | 3 | 119 | 41% | 0.55 | 24% | 35% |
   | EBIT | 1-3 | 140/130/119 | 79/69/71% | 0.54-0.59 | 8-13% | 13-19% |
   | cash-flow proxy | 1-3 | 108/100/92 | 78/72/70% | 0.52-0.57 | 7-11% | 15-23% |

   Revenue outcomes fall below P10 about 25% of the time and above P90 up to 35%, so the revenue band
   is both too narrow and centred too low at longer horizons. EBIT and the cash-flow proxy are
   slightly too wide at h1 and fall short only at longer horizons, because the revenue error passes
   through to them.
4. **Exploratory: a wider uniform width.** Extending the grid (not pre-registered) to 4.0 and 6.0
   gives a development choice of 6.0 with held-out coverage **74.9%** (CI 65.4-82.0%). Pooled
   coverage reaches the target, but EBIT and the cash-flow proxy are then over-covered (81-89%) while
   revenue h2-h3 remains at 49-60% and 49%. A single width is the wrong lever: it fixes the pooled
   number by over-widening the profit metrics.

## Proposal (not implemented; needs Adrian's approval)

- **Change the revenue-growth belief, not the global width.** Recalibrate only the revenue growth and
  fade ranges (the driver behind revenue), with the centre checked against realised growth. Evidence
  for a centring problem: mean PIT of revenue rises to 0.55 at h3 and the upper tail is heavier.
  Candidate: a per-driver width set on the development half, with the held-out check as the acceptance
  test. Expected effect: revenue h2-h3 coverage towards 80% without widening EBIT or cash flow.
- Run the same protocol on the widened grid only as a documented decision. Do not adopt the 6.0
  width: it meets the pooled number for the wrong reasons.
- Caveats: about 1,000 held-out forecasts from 15 companies, overlapping horizons (rough KS and CI),
  and GOOGL, IBM, JNJ and XOM are skipped (no share count / insufficient history). The result is
  a single basket and window, so treat the width as provisional.

## Reproduce

    python scripts/research/band_coverage_study.py --cache-dir <dir with the sec *.bin cache> --workers 4

No geometry source was changed. The study runs offline and writes only under `docs/research/band-coverage/`.

## Recalibration of the revenue bands (issue #360)

Owner decision #277, option 1. Only the revenue growth and growth-fade ranges change, through
`company_from_facts(revenue_width=...)`. The fade half-widths scale with the same factor, relative to
`range_width`. EBIT and the cash-flow ranges stay at 3.0. Script:
`scripts/research/revenue_band_study.py`. Raw output: `docs/research/band-coverage/revenue-width.json`.

- **Development sweep (revenue, pooled horizons):** 35.1 / 43.1 / 50.0 / 56.0 / 61.3 / 64.9% at revenue
  widths 1.0 / 1.5 / 2.0 / 3.0 / 4.0 / 6.0. No width reaches 80%. The flagged choice is 6.0.
- **Held-out at 6.0:** revenue coverage **61.4%** (CI 49.5-73.6%). The acceptance test
  (80% inside that CI) **is not met**. Baseline at 3.0 reproduces the #67 numbers: 60 / 49 / 41% by horizon.
- **Revenue by horizon at 6.0:** 64 / 63 / 56%. Mean PIT 0.37 / 0.41 / 0.46. Share above P90 falls to
  9 / 10 / 19%, from 12 / 15 / 35% at 3.0. PIT is the share of draws below the realised value, so a
  mean below 0.5 means realised growth falls below the belief median more often (beliefs too high at h1).
- **EBIT and cash-flow proxy (held-out, 6.0 vs baseline):** EBIT 73.5% vs 73.0%, cash-flow proxy
  74.7% vs 73.3%. Both move slightly because revenue passes through `project()`. The acceptance
  criterion "unchanged" holds only approximately.
- **Caveat:** the baseline h1 mean PIT is 0.40 here, against 0.53 in the #67 table above. Only the
  coverage figures were checked against that table. The PIT definition needs a check before the table
  is cited again.

Conclusion: width alone cannot bring revenue to 80%. Widening also over-covers profit metrics, as
finding 4 showed. The remaining lever is the centring of the growth belief, which needs a decision
on the revenue centre (issue #360 stays open for it).

## Revenue growth centring and width (issue #360, follow-up)

`scripts/research/revenue_centre_study.py` adds `revenue_shift` (a constant moved onto the growth
low/base/high range) to the width sweep. Other drivers stay at 3.0. Raw output:
`docs/research/band-coverage/revenue-centre.json`.

- **Pass 1, shifts -0.02 to +0.02:** the best development pair was width 6.0, shift -0.02, at 72.0%.
  It is still below 80%, and the optimum sat at the edge of the grid.
- **Pass 2, grid extended to -0.04 and -0.03 after pass 1:** this is a second development search, so it
  is labelled exploratory. The best pair is width 6.0, shift -0.04, at 74.0% on development. Still
  below 80%, and again at the edge.
- **Held-out at 6.0 / -0.04:** revenue coverage **66.1%** (CI 56.6-75.3%). The acceptance test (80%
  inside the CI) **is not met**. Baseline: 50.4%. Revenue by horizon: 72 / 65 / 61%. Mean PIT
  0.48 / 0.52 / 0.56, so the centring is now close to neutral at h1 and h2.
- **EBIT and cash-flow proxy:** EBIT 73.0% (unchanged from baseline). Cash-flow proxy 73.7% vs 73.3%.

Conclusion: a centre shift helps revenue coverage, but it does not reach the 80% target within the
edge of the tested grid. Further shifts are only a dev-tuned search, so the owner needs to decide
whether to adopt one or close #360 as a documented gap.

## Adopted (issue #360, owner approved 2026-12-10)

Owner accepted the documented gap and adopted the calibrated revenue band as the default:
`ADOPTED_REVENUE_WIDTH = 6.0` and `ADOPTED_REVENUE_SHIFT = -0.04` in `nd_geometry/filings.py`.
The revenue growth and fade ranges use these unless a caller overrides them. Fade scales against
`PROTOCOL_RANGE_WIDTH = 3.0`, the width the calibration was run at. Other drivers keep `range_width`.
The 80% revenue target is still not met (held-out 66.1%). Improved revenue modelling is planned
as a new milestone.
