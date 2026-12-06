# app/worker

The platform worker (D13, D20, D26): one process that runs every scheduled job on
procrastinate over Postgres. Queue tables live in schema `jobs` (migration 0005,
frozen procrastinate 3.12.0 SQL) next to the platform's `jobs.definitions`,
`jobs.runs` and `jobs.data_quality` (0004).

```bash
python -m app.worker                 # scheduler + worker
python -m app.worker --check         # health check (exit 0/1), used by Compose
python -m app.worker --run heartbeat [--slot 2026-12-07T09:15-05:00]   # run one job now
```

- Schedule: `schedule.toml` (America/Toronto), or `WORKER_SCHEDULE_FILE`. Each job is
  a procrastinate periodic task with `tzinfo`; a job not in the file is not scheduled.
- Jobs register in `jobs.py` (`register(Job(name, fn, key))`). Every run goes through
  `execute()`: one `jobs.runs` row per idempotency key; a key that already succeeded
  is skipped, a failed key is reused on retry.
- Retries: `TransientError` retries up to 3 attempts with exponential backoff; any
  other error fails the run without retry (spec 05: no retry for `terms`/`bad_data`).
- Missed runs: at start-up each `daily` job is deferred once for its latest slot if
  that slot has no successful run. Older missed slots are not run.
- Connection: `DATABASE_URL`, or `PG*` env plus `PGPASSWORD_FILE` (no secrets in git).

## Database backup (`db_backup`, #144)

Nightly at 03:15 Toronto: `pg_dump --format=custom` into `BACKUP_DIR` (Compose: the
`pgbackups` volume at `/backups`) as `platform-YYYY-MM-DD.dump`, verified with
`pg_restore --list`, newest `BACKUP_KEEP` (14) kept. A backfill date in the past is
recorded as `skipped_past_date`, because a dump cannot be taken for an earlier day.

Restore test into a scratch database:

```bash
docker compose ... exec worker sh -c 'ls -l /backups'
createdb -h <host> -U platform scratch_restore
pg_restore -h <host> -U platform --dbname=scratch_restore --no-owner /backups/platform-YYYY-MM-DD.dump
psql -h <host> -U platform -d scratch_restore -c "select count(*) from jobs.runs"
dropdb -h <host> -U platform scratch_restore
```
