# app/migrations

Alembic migrations for the platform database (Postgres 17).

- `alembic.ini`: config. `script_location` is the directory of the ini file, so
  the same file works in the repo and in the `migrate` container.
- `env.py`: reads `DATABASE_URL`, or `PG*` variables plus a password file
  (`PGPASSWORD_FILE` or `POSTGRES_PASSWORD_FILE`). No secret is kept in the repo.
- `versions/0001_baseline.py`: baseline schema slice. Creates schemas `ref`
  (currencies, exchanges, instruments, instrument_identifiers, option_contracts,
  bond_terms, fx_pairs, instrument_locations) and `auth` (audit_events). Money
  and prices are NUMERIC. ORM models for these tables are in `app/api/db/`.
- `versions/0002_pf_portfolio.py`: schema `pf` (accounts, trades, lots, lot_closures,
  cash_ledger, corporate_actions, orders, targets, watchlist, nav_daily) and the view
  `pf.positions_v`. `trades` and `cash_ledger` are append-only (trigger). Lot method
  (O1, #99) is undecided: lots support FIFO and an optional `trades.close_lot_id`.
  Tests: `PF_TEST_DATABASE_URL=... pytest tests/test_pf_schema.py` (disposable DB only).
- `script.py.mako`: template for `alembic revision`.

Run from the repo root:

```sh
alembic -c app/migrations/alembic.ini upgrade head
```

Round trip (run by the CI `migrations` job):

```sh
alembic -c app/migrations/alembic.ini downgrade base
alembic -c app/migrations/alembic.ini upgrade head
```

Compose usage is in `infra/README.md`. Schema changes after this slice go in
new revisions (0002 onward).
