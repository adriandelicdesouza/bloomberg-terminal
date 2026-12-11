# Belief band calibration (research)

Script: `scripts/research/engine_band_calibration.py`. Output: `results.json`.

The production belief band draws four inputs (growth, margin, WACC, terminal growth) around the base case and reports p10 to p90. The 80% target stays as it is. The one lever tested is the scale `k` on the four draw spreads.

## Protocol
- The 8 basket names, sorted. Development: AAPL, AMGN, CAT, CRM. Held-out: ADBE, AMZN, COST, CSCO.
- On development, the smallest `k` on the grid {1, 2, 3, 4, 6, 8, 10} with coverage of at least 80% is chosen. Then one held-out pass.

## Result

| k | dev coverage | median p90 ÷ p10 (width) |
|---|---|---|
| 1 (current) | 33% | 2.2× |
| 2 | 61% | 4.1× |
| 3 | 72% | 6.4× |
| 4 | 74% | 9.4× |
| 6 | 77% | 16.7× |
| 8 | 84% | 35.9× |
| 10 | 91% | 52.4× |

Chosen `k` = 8. Held-out coverage at `k` = 8 is 100% (bootstrap CI degenerate), with a median width of 18×. At `k` = 1 the held-out coverage is 41% with a width of 1.9×.

## Reading
- **Width buys coverage at a steep price.** At the 80% target the band is about 30 to 40 times wide, so it no longer tells a user a range. A "range" of 2× to 36× is not information.
- **The cause is the centre, not the spread.** The production median sits about 27% below market (see `docs/research/engine-backtest/`). A band centred that far off can only reach the market by spreading out. Widening cannot fix a biased centre.
- **Recommendation:** do not ship a wider band. Fix the base case first (horizon, fade, reinvestment tied to growth), re-run the engine backtest, then calibrate the spread on the corrected centre. Coverage and width should be read together.

## Limits
- 8 names, 4 development and 4 held-out. The held-out CI is degenerate at 100%.
- The four-input draw does not contain the structural error (horizon, fade), so the calibration is only indicative.
