# 09 Migration plan ([D23](01-decisions.md#d23))

The rules:

- Full git history is kept. No force-push and no history rewriting on this repository.
- A source repository is archived only after its content is on `main` here. Nothing is deleted.

## 1. History-preserving imports (M0)

Each repository is imported whole into `legacy/<repo>/` with `git subtree add`. Then later issues move the parts that survive into `packages/` with `git mv`, so `git log --follow` traces each file back to its original commits.

Importing whole keeps every commit reachable, and makes each extraction a small reviewable PR.

| Repo | Ref imported | Command (one issue each) |
|---|---|---|
| equity-research-platform | `m2-ingestion` at 6a38f12, a superset of `main` ([O9](01-decisions.md#o9)) | `git subtree add --prefix legacy/equity-research-platform https://github.com/adriandelicdesouza/equity-research-platform.git m2-ingestion` |
| options-pricing-model | `main` (3605eae or later) | `git subtree add --prefix legacy/options-pricing-model … main` |
| nd-polytope-visualizer | `phase-29-scalable-polytope` (170f700). `master` is stale; every `phase-*` branch is an ancestor of phase-29 | `git subtree add --prefix legacy/nd-polytope-visualizer … phase-29-scalable-polytope` |
| dcf-core | `main` (v0.2.0, a3eca07). `v2` is an ancestor of main, so its commits come along | `git subtree add --prefix legacy/dcf-core … main` |
| forex-research | `main` (4ce0a52 or later) | `git subtree add --prefix legacy/forex-research … main` |

The rules for an import issue:

- **No squash.** `--squash` is never used; it would drop history.
- **Committed work only.** Import only what is committed on the remote ([O8](01-decisions.md#o8)).
  - forex has uncommitted changes to `app/main.py`, `app/static/*` and `fxdata/{cli,dukascopy}.py`, plus untracked `practice/` and paper, replay, backtest and markup pages.
  - The terminal has an uncommitted working-capital fix in a separate worktree.
  - These are Adrian's to decide and are not imported.
- **Exclusions.** `legacy/` is excluded from CI, ruff and import-linter, in a `pyproject.toml` exclude and `.github` paths-ignore.
- **Hygiene.** Check the import for secrets, `.env` files and large data files first. ERP rewrote its history for privacy (ERP D47), so import from the remote, not a local clone. If a large file exists (raw data, Parquet), stop and raise it on the issue. Do not rewrite history.
- **Record the import.** Add a `legacy/<repo>/IMPORTED.md` with the source ref and SHA, the import date, and what is expected to move where.

## 2. Extraction into packages (M1–M2)

| From | To | Notes |
|---|---|---|
| `legacy/equity-research-platform/engine/` | `packages/engine/` | src, tests, golden, fixtures, reference. Keep `version.py`. Merge the root import-linter contracts that guard the reference |
| `legacy/equity-research-platform/backend/src/erp_backend/ingestion/` | `packages/data/src/data/sec/` | SEC client, User-Agent validation, archive, parse. Ported to the platform schema. ERP's own `fin` and `val` workflow is used as reference only |
| `legacy/equity-research-platform/backend/alembic/` | `app/migrations/` (patterns only) | The procrastinate frozen SQL (ERP D41) is reused if [O4](01-decisions.md#o4) is approved |
| `legacy/equity-research-platform/infra/` | `infra/` | Compose base and overlays, env examples, healthchecks |
| `legacy/options-pricing-model/src/options_platform/` | `packages/options/` | Drops the empty `backtesting`, `flow`, `portfolio` and `risk` stubs. `web/` and `ui/` are ported to React pages, not kept |
| `legacy/options-pricing-model/src/nd_geometry/` | `packages/geometry/` | The base for reconciliation (below) |
| `legacy/dcf-core/` | `packages/dcf-oracle/` | v0.2.0 |
| `legacy/forex-research/{fxdata,research,tests,config,ledger}` | `packages/forex/` | A new pyproject, since the repo has none. The `app/` chart and pages are ported to React |

Once a repo's useful content has moved, a follow-up PR deletes `legacy/<repo>/`. The history stays reachable through the subtree merge commit.

## Reconciling `nd_geometry`

There are three copies, and they have diverged ([C3, C4](01-decisions.md#corrections-from-the-code)). The order:

1. **Base:** OPM's `src/nd_geometry`. It is the most hardened: the shared `solve_implied_vol`, `checked_mid`, the wing cap, `calibration.py`, the WACC feasibility check (#10), and 19 commits since the fork.
2. **Port from phase-29 (nd-viz):** `input_overrides` (170f700), plus any module OPM removed that the terminal still uses. Check `engine_api.py` imports before dropping `baseline`, `dashboard`, `history`, `refine` and `topology`. Dashboard and visual-only modules may stay out if nothing imports them.
3. **Port the terminal-only edits** from `backend/vendor/nd_geometry`:
   - `dcf.py`: the Damodaran ERP range 0.0375/0.055/0.0425. This moves into engine defaults when D8 lands.
   - `filings.py`: second CASH tag, SBC deduction, `STALE_DAYS=400`, `GAP_CLIP`, `make_range(center="median")`, net-debt and share fallbacks, quality flags.
   - `company.py`: `market_shares` and `market_debt` parameters.
4. **Switch the DCF to the engine** through `Valuator` ([04](04-engines-and-analytics.md#nd_geometry-calls-the-engine)).
5. **Add a version marker.** `nd_geometry.__version__` and a `version.py`.

Each step is one issue. Each keeps the existing tests of all three copies passing, or replaces a test with a named equivalent.

## Reconciling `dcf_core`

- The terminal vendors `v2` (808de5b). `main` is v0.2.0 (a3eca07), and v2 is its ancestor.
- The oracle uses v0.2.0.
- The terminal's audit and tests that call the vendored v2 are switched to the oracle package, using end-of-period with `mid_year=False`. Any expected values that move are explained in the PR.

## Data migration: JSON and SQLite to Postgres (M2)

The current state ([C1](01-decisions.md#corrections-from-the-code)):

- `data/portfolio_v2.json` holds config, 88 trades, groups, targets and symbols.
- `data/terminal.db` holds `alerts` (0 rows today) and caches.
- `data/signals_*.json` holds signal outputs.

The steps, as one script `app/migrations/data/import_portfolio_v2.py`, run once and idempotently:

1. Back up `data/` (copy `portfolio_v2.json` and `terminal.db` with a timestamp) before anything else.
2. Create `ref.instruments` for every symbol. Resolve identifiers (ticker, exchange, currency). Unresolved symbols are reported, not guessed.
3. Insert `pf.accounts` (`MAIN`, USD).
4. Insert each trade with `fill_price`, `currency`, `fx_usd` and `trade date`.
   - Trades flagged "currency unknown, treated as USD" (issue #24) keep a `data_quality` flag.
   - `fx_usd` is kept as the trade's `fx_to_usd`, with source `portfolio_v2`.
5. Rebuild lots under the approved lot method ([O1](01-decisions.md#o1)). Report realized P&L under both average cost (today's number) and FIFO, so the difference is visible.
6. Move `groups` and `targets` into `pf.targets`.
7. Migrate `alerts` rows, if any, into `notify.rules` (disabled outbound).
8. Do not migrate caches (`price_cache`, `macro_cache`, `engine_cache`, `options_cache`). Jobs rebuild them.
9. Do not migrate signal JSON files. The nightly job recomputes signals.
10. Validate: the trade count and per-symbol net quantity match the JSON, and NAV on a chosen date matches today's `/api/pf/overview` within rounding. Write a reconciliation report to `logs/`.

The JSON file is kept read-only as the rollback source until Adrian signs off.

**Status of the import script (#113).** `app/migrations/data/import_portfolio_v2.py` is dry-run by default. `--apply` writes in one transaction, after copying the sources to a backup directory. Re-runs are idempotent (trades carry `note = portfolio_v2:<id>`). The sources are never modified or deleted. Findings from the seed file `backend/seed/portfolio_v2_seed.json` (71 trades, not the 88 in the spec):
- The two CAD trades (T030, T048) are skipped. The seed has no FX rate for them, and none is invented.
- Step 5: the ledger is average cost (D31), so the lots it maintains use average cost. The script reports FIFO realized P&L separately, and does not store it. Average-cost realized P&L matches the ledger total.
- Step 6: `groups` (31 mappings) are not migrated. `pf.targets` needs a `target_weight`, and the source has none.
- Step 10: the NAV check against `/api/pf/overview` is not done by the script. It needs marks and the live terminal.

## Cutover

| Today | After |
|---|---|
| Terminal: `python backend/main.py` on `:8080` (start.sh) | `api` service on `:8080` ([O14](01-decisions.md#o14)). Same Cloudflare route, no tunnel change |
| OPM web: `options-web.service` (user), `:5002` | Retired after the OPT and SURF pages reach parity |
| forex app: `forex-app.service` (user), `0.0.0.0:8090` | Retired after the FX page reaches parity |
| forex timers: `fx-live-pull`, `fx-daily`, `fx-weekly`, `fx-health`, `fx-backup` (user units in `~/.config/systemd/user/`) | Worker jobs. Units are disabled and stopped after a parity window, not deleted (copies kept in `~/homeserver-ai` registries) |
| OPM chain snapshot (21:30 UTC script) | `chain_snapshot` job |

**Parity** means the new job produces the same files or rows as the old one for at least five consecutive trading days. For forex, that is byte-identical monthly Parquet for overlapping bars. A parity report is attached to the M4 cutover issue.

**Approval boundaries.**
- Stopping and disabling user units is reversible and within the M4 issue.
- Any change to the Cloudflare tunnel, ports exposed beyond localhost and LAN, or system config needs Adrian's explicit approval on the issue first.
- The homeserver registries (`~/homeserver-ai`) are updated in the same change.

## Archive steps

These run only after the repo's content is on `main` here, and the extraction PRs are merged.

1. Add a final commit to the source repo's default branch. It updates the README to say "Moved to bloomberg-terminal/packages/<name> on <date>; archived" and links the path.
2. Close or transfer open issues with a link to the carried-forward issue here: OPM #41 and #51; GIS #15 is not affected.
3. Run `gh repo archive adriandelicdesouza/<repo>` (Adrian's account, from the issue). Never delete.
4. Repos to archive and their order:
   - `equityvaluationengine` and `equity-reserach-platform` in M0, since nothing is imported from them.
     - equityvaluationengine has open issue #1 ("Extremely Poor Output Data"). Close it with a note that its DCF was dropped by D8.
   - The rest in M1 or M2 after extraction: `dcf-core`, `nd-polytope-visualizer`, `options-pricing-model`, `equity-research-platform` and `forex-research`.
5. `geospatial-intelligence` is **not** archived ([D7b](01-decisions.md#d7b)).
