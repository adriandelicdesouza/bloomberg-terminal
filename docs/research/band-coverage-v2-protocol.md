# Revenue band coverage, protocol v2 (issue #277 follow-up)

**Status: DRAFT, not approved. Nothing in this document has been run.** It is
pre-registered: the model change, the company split and the pass bar are fixed
here before any held-out result exists. Once approved, it is committed as-is,
and the held-out run happens once.

## Why a new protocol

Protocol v1 ([band-coverage.md](band-coverage.md)) reached 66.1% held-out revenue
coverage (CI 56.6-75.3%) against an 80% target. Its width and shift were tuned on
the same held-out companies (odd positions of the sorted basket), so that result
cannot establish a pass. Any further tuning on those companies is not a fair test.
v2 uses fresh held-out companies and a model change chosen in advance.

## Model change (the only change to the belief)

Revenue growth centre, per company, per forecast year `t`:

    centre_t = w * g_trailing + (1 - w) * g_prior

- `g_trailing` = the company's mean annual revenue growth over the history window
  (the same window `company_from_facts` already uses).
- `g_prior` = 0.05 (a fixed long-run nominal revenue growth prior, set here).
- `w` = 0.5 (fixed here; not searched).

The range keeps the v1 structure: the revenue growth range is the centre plus or
minus the adopted revenue width (`ADOPTED_REVENUE_WIDTH`, 6.0), and fade scales
against `PROTOCOL_RANGE_WIDTH` as now. EBIT, margin, tax and cash-flow ranges are
unchanged.

The shrinkage weight `w` and prior `g_prior` are the only new parameters. They are
fixed by this document. Changing either after the held-out run invalidates the run.

## Companies

- **Development set:** companies already on disk in the SEC cache that are not in
  the v1 basket. Selection rule: all cached companies outside the v1 basket with at
  least 3 annual revenue observations, taken in ascending ticker order.
- **Held-out set:** companies that have never been used in v1 or in the v2
  development set. The owner names them before the run (a fixed list, committed
  with this document). A company missing from the cache is fetched with the SEC
  User-Agent from env, never written into the repo. Companies that fail the
  history rule are reported as skipped, not replaced.
- No tuning on the held-out set. The only development choice is whether to keep
  the defaults above, and that choice is made on development data alone.

## Pass bar (fixed in advance)

- Metric: share of realised revenue outcomes inside the central 80% band
  (PIT in [0.1, 0.9]), pooled over horizons 1-3, company-clustered bootstrap.
- **Pass:** held-out coverage lies inside its 95% bootstrap CI that contains 80%,
  the same acceptance test as #277.
- **Also reported, not gating:** coverage by horizon; EBIT and cash-flow proxy
  coverage (they must not move by more than 2 points from v1 with the same
  companies); mean PIT by horizon.

## Outcome handling

- **Pass:** propose adopting the change as a new D-number, with the owner's sign-off.
- **Fail:** keep v1 as the default. Record the result, and close #277 as a
  documented gap with v2 as the evidence. No second attempt on these companies.

## Reproduce

Script to be written after approval: `scripts/research/revenue_band_v2.py`.
Output: `docs/research/band-coverage/revenue-v2.json`, with the SHA-256 of every
cache file used.
