# app/api

Platform API (#112): FastAPI routers over Postgres 17, in `app/api`.

- `main.py`: `create_app()` and the write guard. Every non-GET `/api/` request goes through `auth.check`.
- `auth.py`: the write-token and trusted-LAN policy, moved from `backend/auth.py` (#25).
- `deps.py`: database session from `PF_DATABASE_URL` (or `DATABASE_URL`), decimal-string parsing, and the tagged `unavailable` state.
- `routers/`: `pf` (accounts, overview), `trades`, `instruments`, `marks`, `rates` (FX, curves), `econ`, `pred`.
- `db/`: ORM models mirroring the Alembic migrations in `app/migrations`.

Money travels as decimal strings. A missing value returns `{"status": "unavailable", "reason": ...}`, never zero.

Writes: `POST /api/trades`, `POST /api/instruments`, `POST /api/marks`. Each needs the token, a direct trusted-LAN connection, or Cloudflare Access.

Not started yet. The terminal on :8080 is still `backend/main.py`. Serving this app needs its own approved change.
