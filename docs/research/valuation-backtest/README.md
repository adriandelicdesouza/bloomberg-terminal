# Valuation backtest (research, not the production valuation)

Script: `scripts/research/valuation_backtest.py`. Data: `results.json` (per-origin rows and the summary).

- **Set:** 8 names from the calibration basket (AAPL, ADBE, AMGN, AMZN, CAT, COST, CRM, CSCO), 137 year-end origins.
- **Filings:** the offline SEC companyfacts cache. **Prices:** Yahoo daily chart via `nd_geometry.prices`, cached
  outside the repo. The owner approved this research use on 2026-12-10; its terms are the owner's decision.
- **Model:** `nd_geometry.backtest.price_check`, the geometry belief DCF (1,000 draws). This is **not** the
  production `erp_engine` valuation. Read it as a test of the belief model's structure.

## Result

| measure | value |
|---|---|
| market price inside the model's p10 to p90 | 66% |
| market above p90 (model too low) | 30% (about 10% expected) |
| market below p10 (model too high) | 4% |
| median p50 / market | 0.72 |
| origins where p50 is below market | 69% |
| rank correlation of PIT with next-year return | about 0 (n = 129) |

By name (median p50 / market): AAPL 1.09, CAT 1.14, AMGN 0.98, CSCO 0.98, ADBE 0.63, AMZN 0.40, COST 0.45, CRM 0.23.

## Reading

- The model sits below the market in most years, and the market is above the model's p90 about three times as often as a calibrated model would allow. That is the bias the DCF page showed.
- The bias is concentrated in long-growth names (CRM, AMZN, COST, ADBE). Mature names (AAPL, CAT, AMGN, CSCO) are close to the market.
- The position in the belief range has no measurable link to next-year returns (rank correlation about 0). The model does not predict returns, which is expected for a valuation. It does not show a usable signal either.

## Limits

- 8 names and 137 overlapping origins: the bias is consistent across names, but the per-name numbers are rough.
- The geometry DCF, not `erp_engine`. A repeat on the production engine needs the same harness with the production valuation.
- Prices are Yahoo chart data, not a licensed feed.
