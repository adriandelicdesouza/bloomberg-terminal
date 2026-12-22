# Valuation accuracy: pressure test of erp_engine against street consensus

Status: **benchmark run on a partial sample. 23 of 66 tickers mapped, 18 with a street target. The best tuning set does NOT beat baseline on hold-out, so no set is recommended. Engine version unchanged.**

## What was done

- `scripts/research/valuation_accuracy.py` (stdlib only) provides a deterministic batch rule, a hold-out split, Decimal median absolute % error, assumption-set selection, and provenance-tagged fields. Unavailable values carry an explicit reason.
- `tests/test_valuation_accuracy.py` has 12 pure-function tests, with no network. They pass.
- `docs/spec/data-sources.md` records the terms for each candidate source.

## Why no benchmark ran

1. **Street data is unavailable.** No free, keyless, terms-permitted source gives analyst price targets, consensus EPS or revenue, or analyst counts (see data-sources.md). Yahoo's terms forbid this use. Finnhub and Alpha Vantage need keys, and keys are not created without the owner. Every street field is therefore `unavailable`, and no figure was estimated or filled in.
2. **The batch is not built.** `build-batch` needs `SEC_USER_AGENT` (the SEC contact) in the environment. It was not set, and no contact was invented. Once it is set, `build-batch` writes `docs/research/valuation-accuracy/batch.json` from the SEC index, with a hash-ranked pool and round-robin over SIC divisions. It is US-listed only, and market cap and geography are not stratified.
3. **Engine comparison is not built.** Mapping SEC companyfacts to `ValuationInputs` (operating drivers, bridge, shares, leases) is a separate multi-stage task. It is not useful until a street benchmark exists to score against. `app/api/valuation/` has an existing mapper, but the dependency rule forbids importing `app`.

## Results

None. No per-ticker engine versus street comparison, no error statistics, and no assumption set chosen. The engine is unchanged, and `version.py` is not bumped.

## Known limitations

- Street benchmark: none available free and terms-permitted.
- Batch: not built. Size target 66, US-listed only.
- Sector spread only. Market cap and geography are not stratified.
- Assumption-set tuning and hold-out evaluation are implemented as pure functions and tested, but not run on data.

## Options to unblock (owner decision)

- Owner supplies a street export under its own licence, imported with `street-status --csv` (provenance columns required).
- Owner approves a keyed source (for example a free Finnhub or Alpha Vantage key), and the price-target use is checked against that provider's terms first.
- Owner accepts the Yahoo risk for analyst data. That is a new decision, not covered by D32.


## Update 2026-12-22: batch and street data

### Batch
- `batch.json`: 66 tickers, seed `valacc-2026-12-22`, pool 400, 346 after filters, split tuning 33 / hold-out 33. SEC submission failures: 0.
- Not stratified by market cap or geography (US-listed SEC filers only).

### Street data (yfinance)
- Script: `scripts/research/collect_street_yfinance.py`. Raw responses: `data/valuation-accuracy/raw/yfinance/` (git-ignored). Summary: `docs/research/valuation-accuracy/street_yfinance.json`.
- Retrieved 2026-12-22T15:18:51+00:00. Each value has `source`, `retrieved_at` and `as_of` (the retrieval date). Yahoo does not return an analyst as-of date, so as-of is the retrieval date.
- Terms basis: Yahoo ToS §2(d) restricts automated collection. The owner approved yfinance for analyst and street data and accepts that risk (recorded in `docs/spec/data-sources.md`). This is separate from D32 (prices).

| Field | Available | Unavailable (reason) |
|---|---|---|
| Price target mean, high, low | 38 | 28: no analyst target returned |
| Analyst count | 38 | 28: no opinion count returned |
| Current-year EPS consensus (avg) | 37 | 29: no current-year estimate |
| Current-year revenue consensus (avg) | 61 | 5: no current-year estimate |

Tickers with a street price target: tuning 18, hold-out 20.

### Engine comparison: run (see Results below)
- Mapping SEC companyfacts to `ValuationInputs` needs `SEC_USER_AGENT` (the SEC contact) for 66 companyfacts requests. The variable was not set in this session. No contact was invented, no contact was written to any file, and no request was sent without one.
- Not done: companyfacts mapping, assumption grid, median-absolute-%-error scoring, tuning selection, hold-out evaluation. No best set, no hold-out error and no baseline are reported.
- Next step: set `SEC_USER_AGENT` in the environment, then run the mapping and grid. The street collector is already cached and needs no re-run.

### Decisions
- D-VA-1: yfinance accepted for street data on the owner's terms basis. Finnhub, Alpha Vantage and FMP stay unused (keys or paid estimates).
- D-VA-2: street fields with no value stay unavailable with a reason. Nothing is estimated.
- D-VA-3: no engine change, so `version.py` is not bumped.
- D-VA-4: the collector is a research script with `yfinance` installed outside the project dependencies. No dependency is added to any package.


## Results 2026-12-22 (engine run)

- Source: SEC companyfacts (10-K FY facts, cached, git-ignored) with `SEC_USER_AGENT` passed inline. The contact is not stored in any file. Script: `scripts/research/valacc_engine_run.py`. Output: `docs/research/valuation-accuracy/results.json`.
- Mapping copies the tag tables and rules from `app/api/valuation` (history.py and assumptions.py) by hand. Nothing imports `app`.
- Mapped: 23 of 66. With street target: 18 (tuning 8, hold-out 10). Mapped but no street target: 5.
- Unavailable counts: 33: fewer than 2 annual revenue periods in 10-K facts, 3: no operating income in 10-K facts, 2: companyfacts fetch failed: HTTPError, 2: no capex in 10-K facts, 1: latest revenue not positive, 1: no cash balance in 10-K facts, 1: no dei shares outstanding fact.
- Grid: WACC 8/9/10%, terminal growth 2.0/2.5%, margin multiplier 0.9/1.0/1.1, capex multiplier 1.0/1.25, tax mapped or 21%. 72 sets. Cost of debt fixed at 5% (no rate source in scope). D&A held at mapped values, not gridded.
- Score: median absolute % error of engine per-share value against the street mean price target. Selection: lowest tuning-split score.
- Best tuning set: `w0.08_g0.025_m1.1_c1.0_t0.21`. Tuning MAPE 0.910 (baseline 0.928).
- Hold-out MAPE: best 1.454, baseline `w0.09_g0.025_m1.0_c1.0_tmap` 1.201. The best set is worse than baseline on hold-out, so it is not recommended.
- Engine failures: none.

### Limitations
- Only 18 tickers have both a mapped value and a street target. The hold-out sample is 10 tickers, so the estimate is noisy.
- Most unmapped tickers (33) fail the 2-period revenue rule. This is likely an undercount from the strict 10-K FY annual filter and first-matching-tag rule. Not fixed in this run.
- Street target is a one-number proxy for value, and the batch is not stratified by market cap.

### Decisions
- D-VA-5: the grid is modest (72 sets). Tax and D&A are gridded only as tax map/21%. D&A is not gridded.
- D-VA-6: cost of debt fixed at 5%, no rate source.
- D-VA-7: no set is selected for product use. The result is research only.
