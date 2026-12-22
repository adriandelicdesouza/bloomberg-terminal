# infra

Compose files for the platform. One base file plus one overlay per
environment (overlays, not profiles; the ERP pattern):

| File | Role |
|---|---|
| `compose.yaml` | Base: `db` (postgres:17-alpine, named volume, `pg_isready` healthcheck), `migrate` (one-shot `alembic upgrade head`), `worker` (scheduled jobs, `app/worker`, `infra/worker.Dockerfile`, 512 MB) and `api` (platform FastAPI, `infra/api.Dockerfile`, 1 GB, healthcheck on `/api/health`), published on `127.0.0.1:${API_HOST_PORT:-8197}` only |
| `compose.dev.yaml` | Project `platform-dev`. Publishes the db on `127.0.0.1:${DEV_DB_PORT}` (default 55432) only |
| `compose.prod.yaml` | Project `platform-prod`. Publishes no port |
| `migrate.Dockerfile` | python:3.12-slim with alembic, sqlalchemy and psycopg; copies `app/migrations`; runs as non-root `migrate` (uid 10002) |
| `env/*.env.example` | Placeholder env files. Copy to `env/dev.env` or `env/prod.env` (git-ignored) |

## Local one-command start

On a fresh checkout, `scripts/platform-local.sh up` starts the base stack with the
project name `platform-local`. It does the same steps as the sections below, with
no manual setup:

- copies `infra/env/local.env.example` to `infra/env/local.env` (git-ignored) and
  fills in the absolute paths and the numeric group id of the current user;
- generates `secrets/platform/postgres_password` (random, mode 600, git-ignored)
  if it is missing;
- creates `data/forex-data/` (git-ignored) as the empty FX directory;
- runs `docker compose --project-name platform-local ... up -d --build --wait`.

The API is published on `127.0.0.1:${API_HOST_PORT}` (default 8197). The database
is not published on the host. `down` keeps the volume; `reset` deletes it after a
confirmation. Use `PLATFORM_LOCAL_PROJECT=<name>` to run a second copy under another
project name. The script uses no `sudo` and changes no system configuration.

Scheduled worker jobs start on their own schedule and need outbound network access
to their data sources. Without network access the stack still starts, and jobs
report errors in the worker logs.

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

`migrate` runs as the non-root user `migrate` (uid 10002). It cannot read a
root-only file, so it reads the secret through a supplementary group:
`PLATFORM_SECRETS_GID` in the env file is added to its groups (`group_add` in
`compose.yaml`). Give the secret file and its directory that group on the host
(run once, as the owner of the files; no root needed if you are in the group):

```sh
GID=<numeric host gid>          # e.g. the id -g of the account that owns the secrets
# set PLATFORM_SECRETS_GID=$GID in infra/env/<env>.env
chgrp "$GID" "$PLATFORM_SECRETS_DIR" "$PLATFORM_SECRETS_DIR/postgres_password"
chmod 750 "$PLATFORM_SECRETS_DIR"
chmod 640 "$PLATFORM_SECRETS_DIR/postgres_password"
```

The directory needs group execute (`750`) so the group can reach the file.
Other host users get no access. If `migrate` reports "permission denied" on
`/run/secrets/postgres_password`, the group or mode is wrong.

### Write token (optional)

State-changing `/api` routes need a write token for requests that arrive through
Cloudflare (see `app/api/auth.py`). LAN and Tailscale requests need none. To set
the token for the API, write it to a file in the secrets directory:

```sh
umask 077 && printf 'TERMINAL_API_TOKEN=%s\n' "$(openssl rand -hex 24)" > "$PLATFORM_SECRETS_DIR/terminal_api.env"
```

`compose.yaml` loads that file into the `api` service with `env_file`. It is
optional, so a missing file leaves public writes refused. After you change it,
recreate the API with `docker compose ... up -d --no-deps api`. Enter the same
value once in the site's Settings page to send it on writes.

The `worker` service (uid 10001) reads the same file, so it gets the same
`group_add`. Both services need the group, or the `chmod 640` above locks the
worker out.

## Dev

```sh
cp infra/env/dev.env.example infra/env/dev.env   # then edit PLATFORM_SECRETS_DIR
docker compose --env-file infra/env/dev.env \
  -f infra/compose.yaml -f infra/compose.dev.yaml \
  up --build db migrate
# db is then at 127.0.0.1:${DEV_DB_PORT} (default 55432; the test database also uses 55432,
# so set DEV_DB_PORT to another port while both run), user/db from POSTGRES_USER/POSTGRES_DB
# FOREX_DATA_HOST_DIR must be set in dev.env (any directory); it is required by the compose file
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

The `api` and `worker` services are defined in `compose.yaml`. The API is published on `127.0.0.1:${API_HOST_PORT}` (container 8080; default 8197 when the variable is unset). The prod env file on the homeserver sets its own value (8198), so check `API_HOST_PORT` there before you use the port so it does not clash with the
legacy terminal on host 8080. It is bound to loopback only, so it is not reachable from the LAN or the internet.
Moving the public route to the API is a separate cutover that needs Adrian's explicit approval.

## Migrations without Compose

`app/migrations/env.py` reads `DATABASE_URL`, or `PGHOST`/`PGPORT`/`PGDATABASE`/
`PGUSER` with `PGPASSWORD_FILE`. From the repo root:

```sh
alembic -c app/migrations/alembic.ini upgrade head
```

CI runs the same command against a `postgres:17` service (the `migrations` job
in `.github/workflows/ci.yml`).
