# 08 Testing and CI ([D24](01-decisions.md#d24))

## Gates on every PR

All of these run in GitHub Actions on every pull request and on pushes to `main`. A PR merges only when all of them pass.

**Daytime scope (pull requests and pushes to `main`).** Only the cheap gates always run: `ruff`, secrets, the engine version check and the planned package and root tests. The `web` job runs only when `app/web/`, the API, migrations, worker or packages change, and then runs typecheck, lint and vitest. The `migrations` job runs only when the API, migrations, worker or packages change. Build, bundle budget, catalogue and Playwright run only in full runs.

**Full runs.** Only the nightly schedule (`nightly.yml`, 07:00 UTC) and manual dispatch run every gate in full. Pushes to `main` test only what changed, like pull requests. The overnight agent relies on the nightly run as the full safety net.

| Gate | Job | Rule |
|---|---|---|
| Lint | `ruff` | `ruff check` and `ruff format --check` over `packages/`, `app/` and `tests/`. `legacy/` is excluded |
| Package tests | `pytest` matrix, one job per package | `pip install -e packages/<name>[test]`, then `pytest packages/<name>`. Each package installs alone, which proves its declared dependencies are complete |
| App tests | `pytest tests/ app/` | API, worker and contract tests. Postgres 17 runs as a service container |
| Import contracts | `lint-imports` | The import-linter contracts in [02](02-architecture.md#package-boundaries-and-dependency-direction) |
| Engine golden | Part of the engine tests, plus `scripts/check_engine_version.py` | `golden/outputs.json` matches. If any golden file or engine source changed in the PR, `ENGINE_VERSION` or the relevant `MODULE_VERSIONS` entry must also change in `packages/engine/src/erp_engine/version.py` |
| Engine reference | Engine tests | `test_engine_vs_reference.py` and `test_reference_independence.py` (ERP D26) |
| Oracle cross-check | `tests/oracle/` | `dcf_core` and `erp_engine` agree on the shared end-of-period cases within 1e-6 relative ([04](04-engines-and-analytics.md#dcf_core-as-test-oracle)) |
| Forex research rules | forex tests | `test_features_are_causal`, `test_forward_return_excludes_gaps`, `test_ledger_freeze_and_spent` and `test_random_walk_shows_no_skill` are preserved with their names, plus new tests for the purge and sealed blocks |
| P&L reconciliation | portfolio tests | The identity in [04](04-engines-and-analytics.md#portfolio-analytics) holds for every fixture ledger, in native currency and USD |
| Frontend | `web` job | `tsc --noEmit`, `eslint`, `vitest run`, and the generated API types are up to date |
| Secrets | `scripts/check_forbidden.py` | Fails on `.env` files, private keys, and token-like strings in tracked files (ERP D48 pattern) |

## Fixtures

- **Engine:** ERP benchmarks B1–B4 (`fixtures/benchmarks/*.json`), unchanged.
- **Filings:** recorded SEC companyfacts JSON for a few issuers, trimmed, with `synthetic_facts.py` kept from the terminal tests. No live network in CI.
- **Chains:** recorded yfinance chain snapshots (as OPM `scripts/make_smile_sample.py` makes), plus synthetic chains generated from known SVI parameters. The surface fit must recover the parameters within a tolerance, and must reject a synthetic chain that has an arbitrage.
- **Portfolio:** ledger fixtures covering multi-currency buys and sells, partial closes, short sales, splits, cash dividends, coupons, option expiry and assignment, an FX conversion, and a trade correction. Each fixture has hand-computed expected lots and P&L in a YAML file next to it.
- **Providers:** recorded HTTP responses per adapter, using `respx` or `httpx.MockTransport`. One opt-in `@pytest.mark.live` test per adapter, skipped in CI, checks the real endpoint shape. The only switch is `PLATFORM_LIVE_TESTS=1`; no per-adapter switch exists (#364). Adapters that need a key also need that key in the environment (for example `BEA_USER_ID`).
- **Forex:** a small committed Parquet month, plus a synthetic random walk.

## Golden-file policy

- Golden files change only with a version bump of the code that produces them. For the engine, that is `ENGINE_VERSION` or a `MODULE_VERSIONS` entry.
- To regenerate, run `ERP_UPDATE_GOLDEN=1 pytest packages/engine`. Commit the bump and the new golden file together.
- The PR description must explain why the numbers moved.
- Golden files for other packages (surface fits, bond prices) follow the same rule with their own `version.py`.

## Coverage expectations

| Area | Expectation |
|---|---|
| `packages/engine` | Unchanged from ERP. Keep every existing test |
| `packages/portfolio` | Line coverage ≥ 90%, and every ledger branch hit by a fixture |
| `packages/options`, `geometry`, `forex` | Keep all imported tests passing. New code ≥ 80% |
| `packages/data` | Each adapter has success, rate-limit, not-found and bad-data tests |
| `app/api` | Every route has at least one test. Write routes test token, LAN and rejection paths |
| `app/web` | The registry and parser, the history stack, the strips and each page render with fixture data and unavailable states |

Coverage is reported per job and is not a hard gate, except for `packages/portfolio`.

## Existing tests

- The terminal's 15 test files (about 170 tests) keep running until the code they cover moves. They then move with it, or are replaced by an equivalent test named in the PR.
- No test is deleted without a stated replacement.
- Imported repos bring their tests: ERP (86 engine, 490 backend), OPM (about 354), nd-viz, dcf-core (34) and forex (30). They join the matrix as each package is extracted.
