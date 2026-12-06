# 02 Architecture

## Repository layout (target)

```text
bloomberg-terminal/
├── packages/                    # each pip-installable, own pyproject and tests/
│   ├── engine/                  # erp_engine: Decimal valuation engine, golden + reference tests
│   ├── geometry/                # nd_geometry: belief distributions, polytopes, combined view
│   ├── options/                 # options_platform: BSM, CRR, IV, Greeks, quotes, surface
│   ├── forex/                   # fxdata (Dukascopy -> Parquet) and research (walk-forward, ledger)
│   ├── portfolio/               # instruments, trades, lots, cash, P&L, FX to USD, orders (TP/SL)
│   ├── data/                    # provider interfaces, provenance, adapters (proposed, O13)
│   ├── geo/                     # typed client for the external GIS service (D7b, O13)
│   └── dcf-oracle/              # dcf_core, test-only dependency (proposed, O13)
├── app/
│   ├── api/                     # FastAPI: routers, auth, DB session, MCP server (M6)
│   ├── worker/                  # scheduler + job runner (one process)
│   ├── web/                     # React + TypeScript (Vite) terminal UI
│   └── migrations/              # Alembic
├── infra/                       # compose.yaml, compose.dev.yaml, compose.prod.yaml, env examples
├── legacy/                      # temporary landing area for subtree imports (removed per repo after extraction)
├── backend/, frontend/          # current app; shrinks as app/ takes over, then removed
├── docs/spec/                   # this spec
├── tests/                       # cross-package tests (oracle cross-check, reconciliation, contract)
└── CLAUDE.md
```

`backend/vendor/` is deleted once every importer uses `packages/` (M1).

`legacy/<repo>/` holds a full subtree import with history ([09](09-migration-plan.md)). Code moves out of it with `git mv`, so `git log --follow` keeps the history. `legacy/` is excluded from CI and from ruff.

## Package boundaries and dependency direction

```text
app (api, worker, web) ──► portfolio ──► (interfaces) ──► engine, options, geometry
        │                      │
        ├──► data ◄────────────┘ (marks, FX rates, curves via data)
        ├──► forex
        └──► geo
geometry ──► engine          (DCF values only through engine, D8)
geometry ──► options         (shared IV solver and quote rule)
options  ──► data            (only through the provider interface; no direct HTTP)
engine   ──► (nothing)       (stdlib only, ERP D36)
dcf-oracle ──► (nothing)     (used only by tests/)
```

The rules are enforced with import-linter contracts in the root `pyproject.toml`, as ERP does today:

- Nothing imports `app`.
- `engine` imports no other package and no third-party library.
- `portfolio` depends on `engine`, `options` and `geometry` only through small protocol interfaces that it defines (`Valuator`, `OptionMarker`, `BondPricer`), so that tests can stub them.
- Only tests import `dcf-oracle`.
- The independent reference tests in `packages/engine/tests/reference` import neither `erp_engine` nor `decimal` (ERP D26).
- Only `data` and `geo` perform outbound HTTP. `forex.fxdata` is the one exception: it keeps its own Dukascopy downloader, wrapped by a `data` provider.

## Processes and Compose services

The services come from one Compose project, with `infra/compose.yaml` as the base and the `compose.dev.yaml` and `compose.prod.yaml` overlays (the ERP pattern; see [C7](01-decisions.md#corrections-from-the-code)).

| Service | Image or command | Notes |
|---|---|---|
| `db` | `postgres:17-alpine` ([O10](01-decisions.md#o10)) | Named volume. `pg_isready` healthcheck. Bound to 127.0.0.1 only in dev |
| `migrate` | one-shot `alembic upgrade head` | `api` and `worker` depend on it completing |
| `api` | `uvicorn app.api.main:app` | Serves `/api/*`, the MCP endpoint (M6) and the built React app. Healthcheck `/api/health`. Port from env (`PLATFORM_PORT`, default 8080, [O14](01-decisions.md#o14)) |
| `worker` | `python -m app.worker` | Scheduler and job runner ([O4](01-decisions.md#o4)). Owns all scheduled fetches. Writes forex Parquet to a mounted volume. `--check` healthcheck |

Not in Compose:

- **The GIS service.** It is external, with its own Compose ([D7b](01-decisions.md#d7b)). It is reached by `GEO_BASE_URL`.
- **The AI runner.** It runs on the host where the Claude Code login lives ([O18](01-decisions.md#o18), [07](07-ai-framework.md)).

Memory limits are set per service, following ERP D3. `MALLOC_ARENA_MAX=2` follows ERP D33.

Dev and prod run as separate Compose projects (`platform-dev`, `platform-prod`) on different ports and database volumes. Dev never points at prod data.

## Configuration and secrets

- All configuration comes from env, documented in `infra/env/*.env.example` with placeholder values only.
- Secrets live in files under a git-ignored secrets directory (`PLATFORM_SECRETS_DIR`), mounted read-only. These include the DB password, the write token, the FRED, EIA and OpenFIGI keys, and the SEC User-Agent contact.
- The SEC User-Agent is validated at startup as ERP's `validate_user_agent()` does. A missing or placeholder value disables SEC jobs with a visible health error. It never falls back to a made-up contact.
- Feature flags live in env and are shown on `JOBS`:
  - `BOND_CREDIT_SPREAD_ENABLED=0` ([D9](01-decisions.md#d9));
  - `NOTIFY_OUTBOUND_ENABLED=0` ([D21](01-decisions.md#d21));
  - `AI_RUNNER_ENABLED=0` and `AI_API_ADAPTER_ENABLED=0` ([D22](01-decisions.md#d22)).
- Nothing secret is written into tracked files, docs, logs or issue bodies.

## Security model

The terminal's current model carries over from `backend/auth.py`:

- **Reads are open to trusted clients.** Every non-GET `/api/*` request needs the write token (`X-Terminal-Token` or `Authorization: Bearer`, compared with `hmac.compare_digest`). The token comes from the secrets directory.
- **LAN trust.** A request that comes straight from loopback, an RFC1918 range, Tailscale `100.64.0.0/10` or IPv6 ULA/link-local, **with no proxy headers**, needs no token. `TERMINAL_TRUST_LAN=0` turns this off.
- **Cloudflare Access.** With `TERMINAL_TRUST_CF_ACCESS=1`, the Access header is accepted. Today only its presence is checked. JWT verification is proposed in [O16](01-decisions.md#o16).
- **The open POST list** (`OPEN_POSTS`) is kept for pure calculators only: DCF calculate, WACC, option price and option IV. These never write.
- **Headers.** CORS is limited to the platform origin. The CSP header is kept.
- **MCP endpoint.** It sits behind the same token or LAN check. Its proposal tools write drafts only.
- **Exposure.** Nothing new is exposed. The platform reuses the existing `terminal.delicsouza.com` route. Any new tunnel route, port forward or DNS entry needs Adrian's explicit approval.
- **Server protection.** Do not touch unrelated containers, cloudflared, Tailscale, the firewall or system config. No sudo.

## External service: GIS

- `packages/geo` reads `GEO_BASE_URL`, `GEO_AUTH_MODE` (`none` today; GIS has no auth) and `GEO_TIMEOUT_S`.
- Calls are cached per route with a TTL: tiles and breaks long, live events short.
- Every failure maps to a typed `GeoUnavailable` result. The UI renders "GIS unavailable" and never substitutes data.

## Open question: native binaries

D13 allows only an investigation. The M6 research issue answers these questions:

- Can the API, worker and UI ship as one signed binary (for example PyInstaller or Nuitka for Python plus static web assets)?
- What replaces Postgres outside Docker: embedded Postgres or SQLite with feature loss?
- How do updates work?
- What would it take to drop the homeserver?

No architecture change follows without a new decision.
