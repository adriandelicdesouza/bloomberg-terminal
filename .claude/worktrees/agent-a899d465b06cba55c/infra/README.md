# infra

Compose files for the platform. One base file plus one overlay per
environment (overlays, not profiles; the ERP pattern):

| File | Role |
|---|---|
| `compose.yaml` | Base: `db` (postgres:17-alpine, named volume, `pg_isready` healthcheck) and `migrate` (one-shot `alembic upgrade head`) |
| `compose.dev.yaml` | Project `platform-dev`. Publishes the db on `127.0.0.1:${DEV_DB_PORT}` (default 55432) only |
| `compose.prod.yaml` | Project `platform-prod`. Publishes no port |
| `migrate.Dockerfile` | python:3.12-slim with alembic, sqlalchemy and psycopg; copies `app/migrations` |
| `env/*.env.example` | Placeholder env files. Copy to `env/dev.env` or `env/prod.env` (git-ignored) |

## Secrets

Secrets are files in a directory outside the repo, given by
`PLATFORM_SECRETS_DIR` in the env file. The directory is mounted read-only.
Nothing secret is written to tracked files.

Create the database password file yourself (not committed, not logged):

```sh
mkdir -p "$PLATFORM_SECRETS_DIR" && chmod 700 "$PLATFORM_SECRETS_DIR"
umask 077 && openssl rand -base64 32 > "$PLATFORM_SECRETS_DIR/postgres_password"
```

`db` reads it through `POSTGRES_PASSWORD_FILE`. `migrate` reads the same file
through `PGPASSWORD_FILE`.

## Dev

```sh
cp infra/env/dev.env.example infra/env/dev.env   # then edit PLATFORM_SECRETS_DIR
docker compose --env-file infra/env/dev.env \
  -f infra/compose.yaml -f infra/compose.dev.yaml \
  up --build db migrate
# db is then at 127.0.0.1:55432, user/db from POSTGRES_USER/POSTGRES_DB
docker compose --env-file infra/env/dev.env \
  -f infra/compose.yaml -f infra/compose.dev.yaml down        # keep data
docker compose --env-file infra/env/dev.env \
  -f infra/compose.yaml -f infra/compose.dev.yaml down -v     # also drop the volume
```

`migrate` exits 0 when the schema is at head. Run it again after pulling new
revisions.

## Prod

```sh
cp infra/env/prod.env.example infra/env/prod.env   # on the prod host
docker compose --env-file infra/env/prod.env \
  -f infra/compose.yaml -f infra/compose.prod.yaml \
  up --build db migrate
```

The `api` and `worker` services are not added yet (see the spec, 02-architecture).

## Migrations without Compose

`app/migrations/env.py` reads `DATABASE_URL`, or `PGHOST`/`PGPORT`/`PGDATABASE`/
`PGUSER` with `PGPASSWORD_FILE`. From the repo root:

```sh
alembic -c app/migrations/alembic.ini upgrade head
```

CI runs the same command against a `postgres:17` service (the `migrations` job
in `.github/workflows/ci.yml`).
