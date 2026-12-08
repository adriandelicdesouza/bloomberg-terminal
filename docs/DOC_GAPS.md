# Documentation gaps: register

Checked on 2026-12-08 against the code at `9321d86` (branch `claude/project-thread-aqy5zl`).
Each gap lists the evidence, what was changed in the docs, and what is still open.
Code is not changed by this register. Gaps that need a code change or an owner decision are marked **Open**.

## Gaps and status

| ID | Document | Gap | Evidence | Status |
|---|---|---|---|---|
| DG-01 | `README.md` | Project structure is stale. It omits `app/`, `packages/`, `infra/`, `legacy/`, `scripts/` and `docs/spec/`. It also describes `docs/` as only method notes. | `ls` of repo root; `app/`, `packages/`, `infra/` exist | Fixed |
| DG-02 | `README.md` | Testing section lists only `pytest`. The CI gates in `CLAUDE.md` and `.github/workflows/ci.yml` (ruff, per-package pytest, import-linter, migrations, web typecheck/lint/test/build/e2e, secrets check, engine version check) are not documented. | `.github/workflows/ci.yml` jobs | Fixed |
| DG-03 | `README.md` | Port information conflicts. README says the server listens on `0.0.0.0:8080`. The platform API is documented as loopback port `8197`. The README does not say which service is which. | `backend/main.py:2297`; `infra/compose.yaml:98` | Fixed (both ports documented with their service) |
| DG-04 | `README.md` | No consolidated configuration reference. Variables are spread across README, `infra/env/*.example` and code. The README uses `ND_SEC_USER_AGENT`, but the worker and Compose use `SEC_USER_AGENT`. | `backend/main.py:34`; `app/worker/filings.py:154`; `infra/compose.yaml` | Fixed in README (table added). SEC variable names unified in DG-10 |
| DG-05 | `README.md` | Contributing section says "run the test suite before committing". `CLAUDE.md` sets binding rules (issue workflow, PR format, decision rules, engine golden-value rule). README does not point to them. | `CLAUDE.md` | Fixed |
| DG-06 | `README.md` | API notes cover 4 endpoints. Portfolio, alerts, options, signals, engine, forex, econ and other routers exist and are not listed. | `app/api/routers/*.py` (20 routers) | Fixed (pointer to routers and `docs/spec`; full list is not maintained by hand) |
| DG-07 | `infra/README.md` | Says the base `compose.yaml` defines only `db` and `migrate`. It also defines `worker` and `api`. | `infra/compose.yaml` services | Fixed |
| DG-08 | `infra/README.md` | Says the API is published on `127.0.0.1:${API_HOST_PORT}`. `compose.yaml` had no `ports:` entry for `api`. | `grep -rn API_HOST_PORT infra/` | Fixed: loopback mapping `127.0.0.1:${API_HOST_PORT:-8197}:8080` added to `api` in `compose.yaml`, and docs updated. Owner chose this option. Validated with `docker compose config` |
| DG-09 | `docs/spec/README.md`, `CLAUDE.md` | Three different ranges: "D1–D29" (spec index), "D1–D46" (CLAUDE.md), and D63 mentioned in the corrections table. The approved section of `01-decisions.md` actually contains D1–D51. D59–D63 are mentioned only as unmerged branch work. | `grep` of `docs/spec/01-decisions.md`: approved section ends at D51; `CLAUDE.md` | Fixed: `CLAUDE.md` and spec index both say D1–D51. Owner chose D1–D51 after the evidence was shown (first choice D1–D63 was not supported by the file) |
| DG-10 | `README.md`, `infra/env/*.example`, `app/worker` | Two names for the SEC contact: `ND_SEC_USER_AGENT` (legacy backend) and `SEC_USER_AGENT` (worker, Compose). The README documented only the first. | `backend/main.py:29-34`; `app/worker/filings.py:154`; `infra/compose.yaml` | Fixed: `SEC_USER_AGENT` is the standard. Backend, `packages/geometry` and tests read it first, with `ND_SEC_USER_AGENT` as a fallback. README updated. Owner chose this option. Tests: `tests/test_issue_fixes.py`, `packages/geometry` (116 passed), `check_forbidden` clean |
| DG-11 | `docs/PROJECT_ASSESSMENT.md` | A point-in-time review of commit `feaf5ab`. It refers to `backend/vendor/` and to issues #12–#36. Nothing marks it as a snapshot. | file header | Fixed (historical banner added) |
| DG-12 | `README.md` | Run instructions use `python backend/main.py`, but `start.sh` runs it from `backend/` and the platform API runs in Docker. README does not say which one a new reader should use. | `start.sh`; `infra/README.md` | Fixed (both paths described) |
| DG-13 | `README.md` | Development section does not mention the Docker/Postgres platform, migrations or `scripts/ci_local.sh`. | `infra/`, `app/migrations/`, `scripts/ci_local.sh` | Fixed |
| DG-14 | `CLAUDE.md` (layout) | Says `backend/` is "replaced step by step" and sets the target layout. README still describes `backend/` as the product. Two pictures of the repo coexist. | `CLAUDE.md` Layout section | **Open**: owner to decide whether README should describe the target or the current state. Current state is documented in README |

## Not gaps (checked and consistent)

- All relative Markdown links in the repo (excluding `legacy/`, `.claude/` and `node_modules`) resolve.
- The CI gate commands in `CLAUDE.md` exist as scripts or as CI steps: `scripts/check_forbidden.py`, `scripts/check_engine_version.py`, `lint-imports`, and the `app/web` npm scripts.
- Classic DCF endpoints and error codes in README exist in `backend/main.py`.
- `docs/spec/design/` and `docs/spec/frontend/` exist.
