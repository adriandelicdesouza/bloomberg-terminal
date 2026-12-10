# Production-engine backtest (research)

Script: `scripts/research/engine_backtest.py`. Output: `results.json` (per-origin rows and summary).

The production base case, rebuilt from the SEC cache at each year-end with the production `derive()` and `runner.run()`. Only filings public on each as-of date are used. This is the production `erp_engine`, not the geometry model used in `docs/research/valuation-backtest/`.

## Set and assumptions
- 8 basket names (AAPL, ADBE, AMGN, AMZN, CAT, COST, CRM, CSCO). 99 valid origins, 16 origins skipped (3 years of history, or no cash balance reported).
- Risk-free rate: FRED DGS10 on or before each as-of date (historical).
- ERP: held at 4.23% (the stored Damodaran value) at every origin. A historical ERP table is not cached, so this is a known simplification.
- Beta: not stored historically; `derive()` uses its fallback.
- Prices: Yahoo daily chart (owner-approved research use).

## Result

| measure | production engine | geometry model (prior study) |
|---|---|---|
| median fair value / market | 0.73 | 0.72 |
| share of origins with fair value below market | 62% | 69% |
| market above the model's p90 | 44% | 30% |
| market below the model's p10 | 19% | 4% |
| market inside the model's p10–p90 | 36% | 66% |

Negative fair values: 2 origins (CRM 2014 and 2015). They are kept in the summary and are not valid values.

By name (median fair value / market): AMGN 1.63, CSCO 1.20, CAT 1.08, AAPL 0.86, ADBE 0.62, COST 0.48, AMZN 0.32, CRM 0.10.

## Reading
- The bias is the same in both models: the central value sits about 25–30% below the market for most names, and the gap is largest for long-growth names (CRM, AMZN, COST, ADBE).
- It is not uniform. AMGN and CSCO are above market, which is a different failure from the growth names, so one scaling factor will not fix it.
- **The production belief band is too narrow.** The market falls inside the p10–p90 band only 36% of the time, against 80% nominal. Its tails are missing. A band with 36% coverage is not a usable range, and the DCF page's band should be treated with that in mind.
- Early origins (CRM 2014–2015) produce negative values. That is a model failure, and it needs a guard before any output is shown.

## Limits
- 8 names, overlapping origins, 16 skipped. Per-name figures are rough.
- ERP held constant. Historical ERP would move the early years.
- Yahoo prices, not a licensed feed.
