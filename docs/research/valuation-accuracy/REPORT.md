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


## Results 2026-12-22, run 2 (widened mapping; supersedes run 1)

Run 1 mapped 23 tickers and found the best tuning set worse than baseline on hold-out. Run 2 changed the mapping, so the earlier conclusion is revised below.

### Diagnosis of the 33 two-period failures (run 1)
- 21: no standard revenue tag in us-gaap at all (pre-revenue, SPAC or shell-type filers). Genuinely unmappable from these tags.
- 11: foreign private issuers that file 20-F or 6-K, not 10-K. The strict 10-K filter excluded them. This is a real cause.
- 1: TOL. Its first tag (`Revenues`) had one annual row, and the first-tag-wins rule stopped there. Another tag had the other years.

### Widening (run 2)
- Annual forms: 10-K, 10-K/A, 20-F, 20-F/A (FY, duration 350-380 days).
- Tags merged per period end, first listed tag winning per period (app history.py picks one tag per line; this is a deliberate departure).
- Unchanged: the grid, the tuning and hold-out split, the scoring, and the baseline.

### Counts (run 2)
- Mapped: 26 of 66 (run 1: 23).
- With street target: 18 (tuning 8, hold-out 10). The three newly mapped tickers have no street target, so the scored sample is unchanged.
- Unmapped: 40, each with a reason: 25 fewer than 2 annual revenue periods in 10-K facts, 4 no operating income in 10-K facts, 3 no dei shares outstanding fact, 3 no capex in 10-K facts, 2 companyfacts fetch failed: HTTPError, 1 no usable revenue base, 1 no cash balance in 10-K facts, 1 latest revenue not positive. The 21 shell-type filers have no revenue tag, and the 4 with 10-Q-only facts have no annual 10-K or 20-F row.

### Grid and scoring
- 72 sets: WACC 8/9/10%, terminal growth 2.0/2.5%, margin multiplier 0.9/1.0/1.1, capex multiplier 1.0/1.25, tax mapped or 21%. Cost of debt fixed at 5%. D&A not gridded.
- Score: median absolute % error of engine per-share value against the street mean target. Selection: lowest tuning score.

### Result (run 2)
- Best on tuning: `w0.10_g0.025_m1.0_c1.0_t0.21`. Tuning MAPE 0.542 (baseline `w0.09_g0.025_m1.0_c1.0_tmap` 0.627).
- Hold-out MAPE: best 1.486 vs baseline 1.542. The best set is slightly better than baseline here.
- Conclusion: the run-1 finding (best set worse than baseline on hold-out) no longer holds. The hold-out gap is small and rests on 10 tickers, and both sets have MAPE above 1.4. No set is recommended for product use (D-VA-7).

### Limitations
- 18 tickers with a street target; the hold-out has 10. The estimate is noisy.
- Street target is a one-number proxy for value. The batch is not stratified by market cap.
- The 21 shell filers cannot be valued from these tags. A separate source or rule would be needed.

### Decisions
- D-VA-5: the grid is modest (72 sets). D&A is not gridded.
- D-VA-6: cost of debt fixed at 5%, no rate source.
- D-VA-7: no set is selected for product use. The result is research only.
- D-VA-8: run 2 accepts 20-F filers and merges tags per period. Both are departures from the app mapper, applied to the harness only.


## Run 3 (2026-12-22): 150-ticker batch, D&A in grid, bootstrap CI (supersedes runs 1 and 2)

### Batch
- Rule change: `BATCH_SIZE` 66 to 150. Pool (400, hash-ranked), SIC round-robin, and split rule are unchanged. The old 66 batch is in git history (commit 1091621 onward).
- The hold-out split is re-derived for n=150 by the same hash rule: 75 tuning, 75 hold-out. Old membership is not retained, so run 3 is a new sample, not an extension of run 2.
- 150 members, 0 SEC submission failures. Candidates after filters 346. Sector spread: finance 22, manufacturing 22, mining 21, services 21, transport/utilities 21, unclassified 21, retail 9, construction 7, agriculture 3, wholesale 3.

### Street data (yfinance)
- Retrieved 2026-12-22 with provenance per value (source, retrieved_at, as_of = retrieval date).
- Available: price target mean, high and low 83 of 150; analyst count 83; current-year EPS 81; current-year revenue 139.

### Mapping (SEC companyfacts, widened: 20-F and per-period tag merge)
- Mapped 58 of 150. With street target: 42 (tuning 19, hold-out 23). Mapped but no street target: 16.
- Unmapped 92, each with a reason in results.json: 56 fewer than 2 annual revenue periods in 10-K facts, 14 no operating income in 10-K facts, 7 no capex in 10-K facts, 6 companyfacts fetch failed: HTTPError, 6 no dei shares outstanding fact, 1 no usable revenue base, 1 no cash balance in 10-K facts, 1 latest revenue not positive.
- The HTTP errors on companyfacts were not diagnosed. They are probably CIKs without a companyfacts file, but this was not checked.

### Grid and scoring
- 216 sets: WACC 8/9/10%, terminal growth 2.0/2.5%, margin x0.9/1.0/1.1, capex x1.0/1.25, D&A x0.9/1.0/1.1, tax mapped or 21%. Cost of debt fixed at 5%.
- Score: median absolute % error of engine per-share against street mean target. Selection on the tuning split (19 tickers).
- Best: `w0.09_g0.025_m1.0_c1.0_d1.1_tmap`. Tuning MAPE 0.689 (baseline 0.835).
- Hold-out MAPE on 23 tickers: best 1.208, baseline `w0.09_g0.025_m1.0_c1.0_d1.0_tmap` 1.266.
- Bootstrap 95% CI (2000 resamples over hold-out tickers) of best minus baseline: [-0.155, -0.000]. The interval sits just below zero, so the improvement is marginal.

### Caveats
- Selecting the best of 216 sets on 19 tuning tickers risks overfitting. Hold-out is the only independent check, and it is also small.
- Both MAPEs are above 1, so no set is accurate against street targets. The street mean is a noisy proxy, and the sample is not stratified by market cap.
- No set is recommended for product use (D-VA-7). The result is research only.

### Decisions
- D-VA-9: batch size 150, same rule, new split for the new n. Old 66 membership not retained.
- D-VA-10: D&A added to the grid as a multiplier (0.9, 1.0, 1.1).
- D-VA-11: bootstrap over hold-out tickers for the interval.
