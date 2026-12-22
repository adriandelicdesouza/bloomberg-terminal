# Valuation accuracy: pressure test of erp_engine against street consensus

Status: **harness built, benchmark not run. The question cannot be answered yet.**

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
