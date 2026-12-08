# Blocker: out-of-sample belief calibration (issue #8)

## Status

Out-of-sample 80% band coverage has not been measured. No committed basket exists, and the repository
cache holds filings for one company only. The range width in `src/nd_geometry` is unchanged.

## What was checked

- `.cache/` (tracked, `.gitignore` says `.cache/` but the two files are still in the index) contains:
  - `33f715f3ea6d35be66e091c52e3b6cc76d712394.bin`: SEC companyfacts for Netflix (NFLX, `entityName` "Netflix, Inc.").
  - `9104d82c9874f357fcf452bc9aea7046f1b7652c.bin`: the SEC ticker-to-CIK table. It is not filings or prices.
- `tests/fixtures/facts_small.json`: a synthetic fixture ("FIXTURE CO", 10% growth), not a real company.
- `tests/fixtures/nflx_2026-11-13_chain.json`: an NFLX option chain, not historical filings.
- No price history for any company is present in the repository or in `.cache/`.
- No other ticker's companyfacts file exists in the repository or cache.

## What is missing

1. A basket of companies (the issue names no list; a minimum of several names is needed) with SEC companyfacts
   JSON covering their full filing history. Only NFLX is on disk.
2. Historical daily price series for each basket company, for any price-based check (`price_check`).
3. A committed basket manifest (tickers, CIKs, snapshot date, SHA-256 of each raw JSON) so results can be reproduced.

## Why NFLX alone is not sufficient

`backtest_company` on the NFLX facts gives 44% coverage in the central 80% band (`tests/test_backtest_fixture.py`).
That number is in-sample: the same company's history is used to judge the width the model was built with, and
`calibrate_width` is documented as an in-sample sweep. It cannot establish out-of-sample calibration.

## What would be needed

- Download the SEC companyfacts JSON for each basket company once, with the cache directory committed or
  stored under `data/` (not `.cache/`, which is gitignored), and commit the manifest.
- Split the basket by company or by time: fix the width on a development subset, then measure coverage on a
  held-out subset with `backtest_basket` at `range_width=1.0`.
- Run the held-out measurement and compare with 0.80 (the existing xfail test asserts `abs=0.10`).

## Test status

`tests/nd_geometry/test_known_defects.py::test_nflx_80_percent_band_is_calibrated` remains `xfail(strict=True)`.
It is unchanged because no out-of-sample coverage has been measured.

## Related

- Issue #8 (calibration and recommended width).


## Update

The pre-registered protocol for this blocker is in [docs/CALIBRATION_PROTOCOL.md](CALIBRATION_PROTOCOL.md). The data fetch is still pending: it needs an SEC contact in `ND_SEC_USER_AGENT`, which the owner must supply.

## Resolved 2026-11-13

No longer blocked. The owner approved using their email as the SEC contact, the pre-registered protocol was run
unchanged, and the results are in [docs/CALIBRATION_PROTOCOL.md](CALIBRATION_PROTOCOL.md). The belief bands remain
under-covering (held-out 0.65 against 0.80) and the DCF signal shows no out-of-sample edge. Those are findings, not
blockers; the issues stay open for the follow-up work they imply (recalibrated beliefs, a less one-sided signal).
