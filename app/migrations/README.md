# app/migrations

Alembic migrations for the platform database (Postgres 17).

- `alembic.ini`: config. `script_location` is the directory of the ini file, so
  the same file works in the repo and in the `migrate` container.
- `env.py`: reads `DATABASE_URL`, or `PG*` variables plus a password file
  (`PGPASSWORD_FILE` or `POSTGRES_PASSWORD_FILE`). No secret is kept in the repo.
- `versions/0001_baseline.py`: empty no-op revision that starts the history.
- `script.py.mako`: template for `alembic revision`.

Run from the repo root:

```sh
alembic -c app/migrations/alembic.ini upgrade head
```

Compose usage is in `infra/README.md`. Schema changes start in revision 0002.
