# Operations

## Layout on the homeserver
- Repo and venv: `~/forex-research`. Data: `data/raw/YYYY/MM/YYYY-MM-DD.bi5` (Dukascopy 1-minute day files), `data/m15/YYYY-MM.parquet`.
- Logs: `logs/<job>.log`, `logs/status.json` (health), `logs/backfill.log`. Backups: `~/forex-backups/forex-YYYYMMDD.tar.gz` (14 kept; m15 + ledger).

## Services (user systemd, linger on; use `systemctl --user`)
| Unit | Schedule | Does |
|---|---|---|
| forex-app.service | always | uvicorn on 0.0.0.0:8090 |
| fx-live-pull.timer | :06 :21 :36 :51 each hour | `pull --days 2 --if-open` (skips when FX is closed) |
| fx-daily.timer | 02:37 America/Toronto | `pull --days 3` |
| fx-weekly.timer | Sun 04:13 America/Toronto | `pull --days 8 --force` (picks up Dukascopy revisions) |
| fx-health.timer | every 5 min | writes `logs/status.json`; exits 1 when stale/app down/tunnel down |
| fx-backup.timer | 03:41 America/Toronto | tarball of Parquet + ledger |
Data jobs share `data/.lock`; a job that finds it held exits quietly (for example while a backfill runs).

## Public access
- Tunnel `landing-page` (cloudflared, system service). The live config is `/etc/cloudflared/config.yml` (root-owned);
  `~/.cloudflared/config.yml` is a stale copy and is not read by the service.
- Required ingress rule, placed before the 404 catch-all: `forex.delicsouza.com` -> `http://localhost:8090`; then restart cloudflared.
- DNS CNAME for `forex` exists. Cloudflare Access application `forex` uses the shared "authorized email" policy.
- LAN access is plain HTTP and unauthenticated by design.

## Data notes
- Dukascopy day URLs use zero-based months. Days older than 3 days are final and cached forever; recent days are refetched.
- Closed-market periods come padded with flat zero-volume bars; the store drops all bars with volume 0.
- Dukascopy throttles this server hard (503, 429, timeouts, 13-22 s per file). Fetching retries with backoff; failed days get a second pass.

## Common tasks
- Health: `.venv/bin/python -m fxdata.cli health`
- Resume or restart backfill: `nohup .venv/bin/python -u -m fxdata.cli backfill --workers 6 >> logs/backfill.log 2>&1 &`
- Rebuild one month after a code change: rerun backfill (cached raw files make it fast).
- Check timers: `systemctl --user list-timers | grep fx-`
