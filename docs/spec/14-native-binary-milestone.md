# 14 Native binary milestone (proposed)

Status: **proposed, not approved.** This spec is for Adrian's review. It changes nothing in the build and implements nothing.

## Why this needs a decision first

- [D13](01-decisions.md#d13) says: "Shipping native binaries is an investigation only (a research issue in M6)." Turning it into a build milestone changes D13. Per the spec's rules, a change to an approved decision needs Adrian's explicit approval and a new dated entry in `01-decisions.md`.
- Adrian's 2026-12-06 note says the same thing: "FastAPI for now; later investigate shipping binaries (stronger app design, no homeserver dependency)." That is an investigation, not a commitment to build.
- So this document has two parts. Phase 0 is the research spike, which is allowed under D13. Phases 1 to 5 need a yes from Adrian after the spike.

## Goal

Ship the platform as a self-contained program that a user can run with no Docker, no Compose and no homeserver. Concretely, the goal is that the platform runs on a laptop or desktop without reaching the homeserver. It keeps the same features, the same authoritative engine ([D8](01-decisions.md), one engine, `erp_engine`), and the same rules: Python does the financial maths, and free data only.

Non-goals:

- No rewrite of the valuation engine in another language. The CLAUDE.md rule is that Python does the authoritative financial maths, and a second implementation would create a second source of truth.
- No public multi-user product ([00-overview](00-overview.md) out of scope). The release stays private.
- No change to the Cloudflare route, the tunnel or Tailscale without a fresh approval.
- The AI runner does not ship inside the binary. It depends on the host's Claude Code login ([D28](01-decisions.md#d28)), so it stays a host-side process. The MCP server can run beside the app.

## What the binary has to contain

Today the platform is a set of Compose services ([02](02-architecture.md#processes-and-compose-services)):

| Part | Today | In a native build |
|---|---|---|
| `api` | uvicorn serving `/api/*`, MCP and the React build | a frozen Python process |
| `worker` | separate process, procrastinate on Postgres | a scheduler thread or a child process (decision D-B below) |
| `db` | Postgres 17 in Docker | decision D-A below |
| `web` | Vite build served by `api` | static files bundled in the binary |
| `forex` Parquet | mounted volume | a data directory under the user's app-data folder |
| GIS | external service | still external over HTTP; the binary shows "GIS unavailable" when it is off |
| AI runner | host user process | unchanged, host-side |

The packages stay the same: `packages/engine`, `geometry`, `options`, `forex`, `portfolio`, `data`, `geo`. The `import-linter` contracts still hold.

## Options

Each option is a real choice for Adrian. "Your side" means what he would have to do or accept.

### Option 1: Keep Docker Compose on the homeserver (baseline)

- **What it is:** the M0–M4 plan as written. Nothing new is built.
- **Pros:** no new packaging work. Postgres, the scheduler and backups already fit it.
- **Cons:** the platform only runs where the homeserver is. Ties every use to the server and the tunnel.
- **Your side:** nothing changes.

### Option 2: Frozen single-process desktop app

- **What it is:** PyInstaller or Nuitka freezes the API and worker into one executable. It starts a local server on `127.0.0.1` and opens the React app in a native window (for example pywebview, or a thin Tauri or Electron shell that only hosts the window). Data is stored in the user's folder.
- **Pros:** runs with no homeserver and no Docker. One file to install. The UI is the same React app.
- **Cons:** installers need code signing or Windows and macOS will warn. Updates need an updater. Frozen Python makes large binaries (scipy and numpy add a lot of size). Native dependencies must be checked per platform.
- **Your side:** you decide which platforms to ship. Your Surface is Windows on arm64, so Windows arm64 wheels for numpy, scipy and the frozen runtime must be checked in the spike.

### Option 3: Frozen server binary (headless)

- **What it is:** the same freezing, but the output is a server you run on any machine (a laptop, a second server, a VPS). No window. The UI is reached by browser on LAN or Tailscale.
- **Pros:** smallest change to the current design. Keeps the existing security model (write token, LAN and Tailscale trust) unchanged.
- **Cons:** still a server to run. It does not remove the homeserver dependency, it only moves it.
- **Your side:** you pick where it runs. Good if you want portability without a desktop app.

### Option 4: Rewrite hot paths in a native language

- **What it is:** port pricing or the DCF kernel to Rust, Go or C, and call it from Python or replace it.
- **Pros:** speed for large option-surface or Monte Carlo work.
- **Cons:** creates a second engine. That breaks D8 (one engine), the golden tests and the Decimal rules. It does not remove the homeserver either. Not recommended.
- **Your side:** only worth it if a profile shows a real bottleneck. The spike should measure that before anyone picks this.
- **Alternative with the same speed gain and no second engine:** compile the existing Python with Cython or Nuitka and keep the same tests. This is listed as a sub-option of Option 2 or 3.

### Option 5: Thin native client that fetches from the API (Adrian's 2026-12-10 preference)

- **What it is:** a small native binary (desktop window or terminal-style client) with no engine, no database and no scheduler. It fetches every number from the platform API over HTTP, the same `/api/*` contract the React app uses. The API keeps running on the homeserver (Compose, unchanged) or on any reachable host.
- **Pros:** the smallest binary and the least packaging risk, because no scientific Python is frozen. Every number still comes from Python and the one engine ([D8](01-decisions.md#d8)), so the Decimal and NUMERIC rules hold. Nothing new is exposed: the client reaches the existing `terminal.delicsouza.com` route or Tailscale with the write token or LAN trust already in place.
- **Cons:** the homeserver dependency stays. The binary works only when the API is reachable, so it needs an offline or error state that shows "API unavailable" and never fake data. It needs the API contract to be stable enough to generate typed clients (the M3 generated API types cover this).
- **Your side:** this matches "a binary that fetches the API". It is the cheapest native option. It does not meet the 2026-12-06 goal of "no homeserver dependency", so you would choose it knowing that.
- **Possible hybrid:** later, the same client can point at a local headless build (Option 3) without code changes, because only the base URL changes.

## Adrian's answers (2026-12-10)

| # | Question | Answer | Spec effect |
|---|---|---|---|
| 1 | Where data lives | Homeserver (Option 5, no local DB or cache) | Binary is a pure API client. No local storage of financial data |
| 2 | Platforms | Windows arm64 first, then Windows x64 | Phase 2 target is Windows arm64. Check that the chosen toolkit ships arm64 |
| 3 | Network path | Public access, not Tailscale | **Left open (2026-12-12).** Adrian skipped it for now. A public route is a Cloudflare change and needs a fresh yes. Until then the binary reaches the API on the LAN only. See open item N1 |
| 4 | First screens | (a) every page of the terminal | Full page set in the native client |
| 5 | Writes from the binary | (c) everything the web app does | Trade entry and approvals go through the same write path and token |
| 6 | Window type | Native UI, rebuild every page natively (answer (a), 2026-12-12). No webview, nothing wrapped. The executable runs and calls the server the way a traditional terminal application does | Supersedes the React reuse in Option 2. The React app stays the web client; the native client is a second frontend |
| 7 | Installer | Unsigned installer is fine | No certificate purchase. Phase 4 uses an unsigned installer with a SmartScreen warning |
| 8 | Offline | (b) keep last values with timestamps, with a warning | Show last-known values, each with its as-of time and a visible "stale, API unavailable" banner. Never fill blanks with data |

### Resolved and open (2026-12-12)

- **Native UI: resolved.** Option (a): every page is rebuilt natively. The binary is a standalone executable with no webview. It calls the platform API over HTTP, as a traditional terminal application calls its server.
  - *Consequence:* the native client carries the full M3 page set (HELP, PORT, TRD, WL, the security pages, FX, RATES, WIRP, PRED, ECO, VOLS, GEO, JOBS). It is a second frontend beside the React web app, so the shared contract is the typed API.
  - *Consequence:* the M3 spec in [frontend/](frontend/README.md) and the command-line grammar in [06](06-frontend.md) are the source for the native pages. Each page needs a parity check against the web build.
- **N1. Public access: open.** Adrian skipped this for now. Nothing in this spec opens a route. The binary works on the LAN only until a decision is made. Any route needs a fresh yes, and Cloudflare Access with JWT checks ([O16](01-decisions.md#o16)) is the path to consider.

## Decisions for Adrian

These are not yet decided. Each carries the `needs-decision` label when it becomes an issue.

**D-A. Database in the binary.** Postgres is the system of record ([D13](01-decisions.md#d13)). It is also used for NUMERIC money, the procrastinate job queue and the migrations.
- **A1. Bundle a real Postgres** (an embedded or portable build started by the app). Keeps every decision in the spec. Cost: a bigger download and a managed child process per platform. Good fit for Option 2.
- **A2. Port to SQLite.** Smaller and simpler to ship. Cost: the NUMERIC type becomes decimal text with checks. Procrastinate has to be replaced. Some features may lose behaviour. This changes D13 and the data model.
- **A3. Keep Postgres on the homeserver and make the binary a client.** Only the UI and engine run locally, with data on the server. This does not meet the "no homeserver" goal, so it is listed for completeness.
- **Recommendation:** A1. It keeps every approved data decision. The spike must confirm that a bundled Postgres starts on Windows arm64 and on the other target platforms.

**D-B. Scheduler in the binary.** Today the worker is a separate process on procrastinate ([O4](01-decisions.md#o4), [D26](01-decisions.md#d26)).
- **B1. Keep a separate worker child process** started by the app. Same behaviour as today. Cost: two processes to supervise.
- **B2. Run the scheduler in the API process** with APScheduler. Simpler to ship. Cost: procrastinate would need to go, and that changes D26.
- **Recommendation:** B1 for the first release, so the job behaviour stays the same.

**D-C. Which option to build.** This is the reading Adrian needs to confirm. My recommended reading is Option 2 with the headless server from Option 3 as a by-product, because both come from the same freeze step.
- **Option 2 (desktop app):** best "no homeserver" result, most packaging work.
- **Option 3 (headless binary):** least work, keeps a server, good for portability.
- **Option 1 (stay on Compose):** no build, nothing changes.

**D-D. Platforms and signing.** Windows arm64 (your Surface), Windows x64, macOS, Linux. Each one needs a build, a test run and code signing for a smooth install. Signing certificates cost money, so per the project rules this needs your approval before anything is purchased.

**D-E. Updates.** How does a new version reach the app? Options: a manual download, or an in-app updater that checks a signed release manifest. Needs a decision before the installer phase.

**D-F. Data location.** The app keeps data under the user's app-data folder (for example `%APPDATA%` on Windows) with a backup job. The secrets directory moves from the server path to a user-owned file. Needs your confirmation.

## Phases

### Phase 0: Research spike (allowed under D13)

No product code is shipped. The spike produces a written report and a go or no-go.

Work:
- Freeze the current `app/api` and `packages/*` with PyInstaller and with Nuitka, on Linux and on Windows arm64. Record size, start time and failures.
- Check that numpy, scipy and the other pinned wheels install on each target.
- Start a bundled Postgres from a child process on the same platforms (A1) and time its startup.
- Profile the engine and option-surface code on the fixtures to see whether any native rewrite is needed (Option 4). Expected result: no.
- Check the frozen app against the existing tests (`pytest packages/*`, `pytest tests app`).

Exit criteria:
- [ ] A written report in `docs/spec/research/native-binary-spike.md` with measured sizes, start times and failures per platform.
- [ ] A recommendation among Options 1–4 and each D-decision, with the reasons.
- [ ] A go or no-go. Adrian reviews it before Phase 1.
- [ ] No change to `main` except the report. No change to the Compose services or the tunnel.

### Phase 1: Decisions

- [ ] Adrian approves a new dated D-entry in `01-decisions.md` that replaces the D13 investigation-only line for the chosen option.
- [ ] D-A to D-F are recorded as approved or as proposed, and the `needs-decision` issues are closed.

### Phase 2: Single-binary prototype

- [ ] A build script (`packaging/`) produces one executable for one platform, chosen in D-D.
- [ ] The executable starts the API, serves the built React app and opens a window or a browser URL.
- [ ] The same API contract tests pass against the frozen build.
- [ ] Engine golden values are unchanged, and `scripts/check_engine_version.py` passes.
- [ ] The build is reproducible: the same inputs produce the same hashes or the same dependency lock.

### Phase 3: Storage and jobs in the binary

- [ ] The chosen database (D-A) starts from the binary and runs `alembic upgrade head`.
- [ ] The chosen scheduler (D-B) runs each D20 job on a fixture schedule.
- [ ] A backup and restore round trip works from the binary's data folder.
- [ ] The P&L reconciliation tests and the forex causality and ledger tests pass unchanged.

### Phase 4: Installers, signing and updates

- [ ] Installers for the platforms in D-D, built by CI.
- [ ] Signing done only after purchase approval (D-D).
- [ ] Update path from D-E is tested from one version to the next.
- [ ] Notifications stay off (`NOTIFY_OUTBOUND_ENABLED=0`), and the AI runner stays off by default.

### Phase 5: Parity and the homeserver

- [ ] A parity report shows the binary and the Compose stack give the same results on the reference fixtures.
- [ ] Compose stays as a supported path for the homeserver. It is not removed.
- [ ] No change to the Cloudflare route, Tailscale, the firewall or systemd on the homeserver without a fresh approval.

## Risks

- **Postgres in the binary** is the largest risk. A1 may be heavy. A2 changes approved decisions.
- **Frozen scientific Python** (numpy, scipy, plotly) is large and sometimes fails on new platforms. Windows arm64 is the most likely place to fail.
- **The AI runner** cannot ship inside the binary. Anything that depends on it stays a host-side feature.
- **Secrets.** The SEC User-Agent contact and API keys must not be written into the binary or its build output ([D7](01-decisions.md#d7)). They are read from the user's secrets file at run time.
- **Scope creep.** A native build can pull the milestone into M3 and M4. Phase 0 is the only part that starts now.

## Acceptance criteria for the whole milestone

- Adrian has approved a dated D-decision that allows the build.
- The app runs on the chosen platform with no Docker and no homeserver, and it keeps the authoritative-engine and free-data rules.
- All existing gates pass: ruff, per-package pytest, `pytest tests app`, `lint-imports`, `check_engine_version.py`, `check_forbidden.py`, and the web typecheck, lint and tests.
- Compose on the homeserver still works.
- The spec and `10-milestones.md` record the outcome. The milestone is a new row in the tracker, not part of an earlier one.
