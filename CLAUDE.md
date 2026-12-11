# CLAUDE.md: rules for agents working in bloomberg-terminal

This repository is growing into Adrian's unified investment platform. The spec is in [docs/spec/](docs/spec/README.md). Read the parts your issue links to before you start.

## Binding rules

**Decisions**
- [docs/spec/01-decisions.md](docs/spec/01-decisions.md) D1–D51 are approved. Do not re-open them. (Range checked against the approved section on 2026-12-08, DG-09.)
- If your work depends on an item under "Proposed / open", stop and ask on the issue. Such issues carry `needs-decision`.

**Financial correctness**
- **One valuation engine.** Every DCF value comes from `erp_engine` (`packages/engine`). Do not add another DCF. `dcf_core` is a test oracle only.
- **Python does the authoritative financial maths.** Money and prices use Decimal in the engine and portfolio, and NUMERIC in Postgres. The browser formats numbers and does no financial calculations.
- **Never fabricate data or sources.** Every stored value keeps its source, retrieval time, and as-of date or vintage. Show unavailable data as unavailable. Options flow, real-time quotes and full historical chains are not available free; label them so.
- **Free data only.** Each source sits behind a provider interface in `packages/data`. Before building an adapter, verify the source's current terms, rate limits and endpoints. Drop a source whose terms forbid this use.
- **No Excel formula engine. No broker execution.** TP and SL are paper levels inside the terminal (owner decision D52): a hit closes the paper position in the portfolio and writes an integrity-log row. No broker or outbound order is ever sent.
- **Forex research rules are unchanged** (D11): no lookahead, purged walk-forward, sealed test blocks, append-only ledger, pre-registered pass bar. The research suite never books P&L.

**AI**
- AI writes drafts only (D22). It never produces authoritative numbers, and never changes holdings, trades or orders without Adrian approving a draft.

**Switches that ship off**
- Outbound notifications ship disabled (`NOTIFY_OUTBOUND_ENABLED=0`).
- The AI runner and the API adapter ship disabled.
- The bond credit spread ships disabled.

**Secrets**
- Never commit `.env` files, keys, tokens or the SEC User-Agent contact. Configuration comes from env and a git-ignored secrets directory. Example files hold placeholders only.

**Server protection**
- Do not touch unrelated Docker containers, the Cloudflare Tunnel, Tailscale, the firewall or system config. No sudo.
- Do not expose any service. A new tunnel route, port forward, DNS entry or firewall opening needs Adrian's explicit approval on the issue first.

**Dependencies**
- Add only dependencies listed in [O15](docs/spec/01-decisions.md#o15). Anything else needs a `needs-decision` issue.
- Never TradingView or its libraries.

**Git**
- Keep history intact. Never force-push, rebase published branches, or rewrite history.
- Use `git subtree add` without `--squash` for imports. Move code with `git mv`.
- Stage by explicit path.

**Package dependency direction**
- Respect it ([02](docs/spec/02-architecture.md#package-boundaries-and-dependency-direction)). Nothing imports `app`.
- `packages/engine` stays stdlib-only.
- Only `packages/data`, `packages/geo` and `forex.fxdata` make HTTP calls.

**GIS**
- `geospatial-intelligence` is an external service, reached only through `packages/geo`. Do not merge its repo, database or Compose. If it is down, show "GIS unavailable".

## Issue workflow

1. **Pick one issue.** Take an `agent-ready` issue from the milestone's tracking issue, in order. Check that its `Depends on` issues are closed.
2. **Branch** from `main` as `issue-<n>-<short-slug>`.
3. **Stay in scope.** Do what Scope says, nothing in Out of scope. If the work turns out bigger than one PR, stop, comment on the issue, and propose a split.
4. **Test.** Add or move tests as listed under Tests required. Run the gates locally (below).
5. **Push and open a PR** titled `<summary> (#<n>)`. Its body includes `Closes #<n>`, what changed, how it was tested, and any spec updates. Agents may commit and push on their branch and open PRs (D25). Adrian merges to `main`.
6. **Update the spec** if the work settles an open point or changes a described behaviour. Tick the item on the tracking issue when the PR merges.

Every work-task issue body has these sections, in this order: Context, Scope, Out of scope, Files likely touched, Acceptance criteria, Tests required, Depends on, Definition of done. Decision issues, trackers and spec changes use the other shapes in [11-issue-templates](docs/spec/11-issue-templates.md).

## Test gates

These run in CI on every PR ([08](docs/spec/08-testing-and-ci.md)):

```bash
ruff check . && ruff format --check .
pytest packages/<name>            # per package, installed alone: pip install -e packages/<name>[test]
pytest tests app                  # app and cross-package tests (needs Postgres 17 for DB tests)
lint-imports                      # dependency direction
python scripts/check_engine_version.py   # golden values change only with a version bump
python scripts/check_forbidden.py        # no secrets in tracked files
cd app/web && npm run typecheck && npm run lint && npm test
```

Until the M0 CI issue lands, the existing gate is `pytest` at the repo root (`.github/workflows/tests.yml`).

- **Engine golden values** change only when `packages/engine/src/erp_engine/version.py` is bumped in the same PR, with the reason in the PR body.
- **The P&L reconciliation tests** and **the forex causality and ledger tests** must never be weakened.

## Layout (target)

`packages/{engine,geometry,options,forex,portfolio,data,geo,dcf-oracle}`, `app/{api,worker,web,migrations}`, `infra/`, and `legacy/<repo>/` (temporary history imports, excluded from CI). The current `backend/` and `frontend/` are replaced step by step. `backend/vendor/` is removed at the end of M1.
