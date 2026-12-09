Closes #

## Summary

<!-- What changed, in two or three sentences. -->

## Why

<!-- The problem this solves, or the issue it implements. -->

## Changes

-

## How it was tested

- [ ] `ruff check . && ruff format --check .`
- [ ] `pytest packages/<name>` for each package touched
- [ ] `pytest tests app` (DB tests need Postgres 17)
- [ ] `lint-imports`
- [ ] `python scripts/check_engine_version.py` (engine golden values, if touched)
- [ ] `python scripts/check_forbidden.py`
- [ ] `cd app/web && npm run typecheck && npm run lint && npm test` (web, if touched)

Results or notes:

## Financial and data checks

<!-- Delete this section if the change does not touch calculations or data. -->

- [ ] Calculations use `Decimal` (engine, portfolio) or `NUMERIC` (Postgres), not floats
- [ ] Stored values keep their source, retrieval time and as-of date
- [ ] No second DCF implementation; values come from `erp_engine`
- [ ] Engine golden values changed only with a version bump, and the reason is below

## Docs

- [ ] README or `docs/spec/` updated if behaviour changed
- [ ] No secrets, `.env` files or personal contact details in the diff
