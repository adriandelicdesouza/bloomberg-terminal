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

## Market and filings jobs (M4a, #138 to #140)

| Job | Module | Window and key | Sources |
|---|---|---|---|
| `prices_fx_daily` | `app/worker/prices.py` | last `PRICES_LOOKBACK_DAYS` (7) to the slot date; key `prices_fx_daily:<date>` | yfinance closes, FRED H.10 FX with yfinance fallback |
| `filings_check` | `app/worker/filings.py` | SEC submissions diff for US filers; key `filings_check:<date>` | SEC EDGAR (needs `SEC_USER_AGENT`) |
| `hydrate_new` | `app/worker/hydrate.py` | every 2 minutes; instruments with no stored close: 400 days of closes, CIK and filings, one chain snapshot and surface; a failed stage is flagged `hydrate_failed`, retry after a day | yfinance, SEC EDGAR |
| `revalue_rescore` | `app/worker/revalue.py` | NAV per account per date into `pf.nav_daily`; key `revalue_rescore:<date>` | stored `market.prices_daily` and `market.fx_daily` |

Backfill runs the same code over a window, for example:

```bash
python -m app.worker --run prices_fx_daily --from 2026-11-08 --to 2026-12-07
python -m app.worker --run revalue_rescore --from 2026-11-08 --to 2026-12-07
```

Universe for prices and FX: instruments traded in `pf.trades`, rows of `pf.watchlist`,
and `PRICE_BENCHMARKS` (default `SPY,QQQ`). Unavailable values are flagged in
`jobs.data_quality` for the run and are never filled in.
`revalue_rescore` does not yet run engine, belief, audit or signal steps (#140).

## Option chain snapshot (`chain_snapshot`, #141)

Weekdays 17:45 Toronto, after `prices_fx_daily` so the spot is the same day's close. For the prices
universe it snapshots the nearest 12 listed expiries (`CHAIN_MAX_EXPIRIES`, `CHAIN_MIN_DAYS`) from
yfinance into `market.option_chain_snapshots`, then fits the surface (parity forward, SVI with the
arbitrage checks) and writes `vol_surfaces`, `vol_surface_inputs`, `vol_grid_daily` and
`vol_metrics_daily`. The Treasury par curve for the day is stored in `market.yield_curves` when
missing. Run it now: `python -m app.worker --run chain_snapshot [--slot ...]`. A name with no
listed options, no recent close or no curve is a flagged gap, not a failure. Limits (no dividend
schedule, no per-contract de-Americanisation) are written as data-quality flags on every run.
yfinance is limited to one request per second, so a run takes several minutes.
