# Contributing

Thank you for looking at this project. This guide covers how to set up the repository, run the tests and send a change.
The project's operating rules for contributors and AI agents are in [CLAUDE.md](CLAUDE.md), and the approved design
decisions are in [docs/spec/01-decisions.md](docs/spec/01-decisions.md). Please read those before changing financial
logic.

Everyone taking part is expected to follow the [Code of Conduct](CODE_OF_CONDUCT.md).

## Before you start

* For a bug, search the existing issues first, then open one with the bug report template.
* For a feature or a change in behaviour, open an issue first so the approach can be agreed. The spec in `docs/spec/`
  records what is planned.
* For a security problem, do not open an issue. Follow [SECURITY.md](SECURITY.md).

## Set up

Requirements: Python 3.12, Node.js 20 or later, and Docker for the Postgres 17 database used by the platform tests.

```bash
git clone https://github.com/adriandelicdesouza/bloomberg-terminal.git
cd bloomberg-terminal
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

See the README for running the legacy terminal and the platform.

## Run the tests

Run the gates that CI runs. The full list is in [CLAUDE.md](CLAUDE.md#test-gates) and the README:

```bash
ruff check . && ruff format --check .
pytest packages/<name>            # one package at a time: engine, geometry, options, forex, portfolio, data, geo, dcf-oracle
pytest tests app                  # cross-package tests (database tests need Postgres 17)
lint-imports                      # package dependency direction
python scripts/check_engine_version.py
python scripts/check_forbidden.py # no secrets in tracked files
cd app/web && npm run typecheck && npm run lint && npm test && npm run build
```

`scripts/ci_local.sh` runs the same checks on your machine.

## Rules for financial code

* Python does the authoritative financial calculations. The browser formats numbers and does no financial maths.
* Money uses `Decimal` in the engine and portfolio code, and `NUMERIC` in Postgres.
* Every DCF value comes from `erp_engine` (`packages/engine`). Do not add a second DCF implementation.
* Engine golden values change only when `packages/engine/src/erp_engine/version.py` is bumped in the same change, with
  the reason in the pull request.
* The P&L reconciliation tests and the forex causality and ledger tests must not be weakened to make a change pass.
* Every stored data value keeps its source, retrieval time and as-of date. Show unavailable data as unavailable. Do not
  invent figures or sources.
* Only add a dependency that is listed in the spec (see O15 in `docs/spec/01-decisions.md`). Anything else needs an
  issue first.
* Do not commit `.env` files, keys, tokens or personal contact details. Configuration comes from environment variables
  and git-ignored files.

## Making a change

1. Fork the repository, or create a branch if you have write access.
2. Keep the change to one purpose. Do not mix refactors with behaviour changes.
3. Add or update tests for the change. Regression tests are required for any calculation change.
4. Run the test gates above.
5. Update the docs when behaviour changes (README or `docs/spec/`).
6. Commit with a clear message that says what changed and why. Do not rewrite published history.
7. Open a pull request. Fill in the pull request template and link the issue with `Closes #<number>`.

## Review

A maintainer reviews each pull request. Reviews may ask for changes or for tests. Please respond to review comments in
the same pull request. Maintainers merge changes once the gates pass and the review is complete.

## Licence of contributions

This is a proprietary, all-rights-reserved project (see [LICENSE](LICENSE)), not open source. Contributions are
accepted only with the copyright holder's prior written permission. Do not submit code unless you have been granted
that permission. By submitting a change you agree that it may be used under the same terms.
