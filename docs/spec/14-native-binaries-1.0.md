# Release 1.0: native binaries for x64 and arm64

**Status: Proposed.** This is not an approved decision. It changes D13 ("Shipping native binaries is an investigation only") and needs Adrian's decision before any build issue is worked. The open decisions are listed at the end, under [Decisions needed](#decisions-needed).

## Purpose

Ship the terminal as a native program that runs on a user's machine with no Docker, no homeserver and no hand-built Python environment. Release 1.0 is for Adrian's own machines first, then for anyone he chooses to share it with. The platform stays private (D13, "release private for now").

## Assumptions (to confirm)

- **Platforms.** Windows and Linux are the primary targets, because Adrian's laptop runs Windows and the homeserver runs Linux. macOS (Apple Silicon and Intel) is a stretch target for 1.0.
- **Architectures.** x64 (`x86_64`) and arm64 (`aarch64`) on each platform.
- **Scope.** The FastAPI API, the scheduler/worker, and the built React UI. No change to the valuation, portfolio or forex rules.

Release 1.0 targets: `windows-x64`, `windows-arm64`, `linux-x64`, `linux-arm64`. macOS is listed in the milestone as optional.

## What the spec changes

| Area | Today (D13, approved) | Release 1.0 proposal |
|---|---|---|
| Distribution | Docker Compose on the homeserver | One archive per target: a folder with the program and its bundled Python runtime |
| Processes | API + one worker from Compose | The same two roles, started by one launcher, as two child processes on localhost |
| Database | Postgres 17 is the system of record | **Open** (see D-N2). Default proposal: embedded Postgres for the binary, or SQLite with a feature list |
| Forex bars | Parquet | Unchanged |
| UI | Static build served by the API | Unchanged: static files bundled inside the archive |
| Network | Behind Cloudflare Access on the homeserver | Bound to `127.0.0.1` only. No outbound listener. No tunnel route |

Nothing in the valuation, portfolio or research packages changes. `erp_engine` stays the only DCF path, and the golden-value rule is unaffected.

## Packaging approach

1. **Python runtime.** Freeze the API and worker with PyInstaller in one-folder mode. This is the lowest-risk choice for FastAPI, SQLAlchemy and numpy/scipy. Nuitka is the alternative if start-up size or speed matters more. Either needs an O15 entry, so it is a decision (D-N3).
2. **Launcher.** A small entry point starts the worker and the API on `127.0.0.1` with a random free port, then opens the system browser at the terminal. It does not add a webview library. A webview shell (such as pywebview) is an alternative that needs an O15 entry.
3. **Static assets.** The React build (`app/web/dist`) is copied into the bundle. The API serves it, as it does today.
4. **Configuration.** Read from environment variables and the user's config directory, never from a committed `.env`. The default is `NOTIFY_OUTBOUND_ENABLED=0`, `AI runner disabled` and `API adapter disabled`, as the project rules require.
5. **Secrets.** Data-provider keys (for example FRED) are read from the user's config directory. No key is ever bundled in an archive.

## Build and CI

- **One native runner per target.** PyInstaller cannot cross-compile, so each target builds on its own runner: `windows-x64`, `windows-arm64`, `ubuntu-x64`, `ubuntu-arm64`. Arm64 runners must be checked for availability and cost on this repository before the build issue is written.
- **Workflow.** A new `release.yml` runs on version tags only. It runs the full gates first (`08-testing-and-ci.md`), then builds each target, then smoke-tests the bundle: start it, call `/health`, load `/`, stop it.
- **Artifacts.** Each target produces `terminal-1.0.0-<os>-<arch>.zip` (Windows) or `.tar.gz` (Linux), plus a SHA-256 file. A release is a draft until Adrian publishes it.
- **Clean up.** Per the workspace rules, build folders and caches are removed after each build, and the homeserver is never used for scratch builds.

## Signing and updates

- **Windows.** An unsigned build shows a SmartScreen warning. Signing needs a code-signing certificate, which is paid. Buying one needs Adrian's approval first (D-N4).
- **Linux.** Distributed as an archive with checksums. No signing for 1.0.
- **Updates.** Not in 1.0. Users download the next archive. An in-app update check is a later milestone.

## Milestones

| Step | Work | Exit |
|---|---|---|
| B0 | Decide the open items below. Record the answers in `01-decisions.md` | Decisions recorded |
| B1 | Launcher and PyInstaller spike on `linux-x64` (the research spike from M6) | Bundle starts, serves `/health` and the UI on localhost |
| B2 | Storage decision implemented (embedded Postgres or SQLite) with migrations tested | Bundle runs the portfolio and valuation flows on a clean profile |
| B3 | `release.yml` for all four targets, smoke tests, checksums | Four archives built from a tag |
| B4 | Windows signing (if approved), install notes, known limitations | Adrian runs each archive on his own machines |
| B5 | Optional: macOS arm64 and x64 | Archive builds and passes the smoke test |

B1 is the M6 research spike. The rest needs the D13 change first.

## Tests required

- Bundle smoke test per target: start, `/health`, UI load, clean shutdown, no listener on a non-loopback address.
- Golden values and P&L reconciliation tests run against the bundled code (no change to the test rules).
- A test that the bundle contains no `.env` file and no key file (`scripts/check_forbidden.py` extended to the archive).
- A test that the outbound switches are off by default in the bundle.

## Out of scope for 1.0

- Public or multi-user release.
- Auto-update.
- Cloud or homeserver hosting of the bundle.
- Any new data source or any new Python dependency beyond the decisions below.

## Decisions needed

Each item needs Adrian's answer before the related build issue is written. Each option is stated in full so the answer is quick.

- **D-N1. Targets.** (a) Windows and Linux, x64 and arm64 (recommended; matches the laptop and homeserver). (b) Add macOS now. (c) Linux only for 1.0.
- **D-N2. Database in the binary.** (a) Embedded Postgres, which keeps one schema and the existing migrations but adds a large bundle and a new process (recommended if the schema must not change). (b) SQLite, which is small and simple but needs a port of migrations and drops some Postgres features. This reopens D13's "Postgres is the system of record". (c) Keep Docker for the database and ship only the app. Not a binary in the strict sense.
- **D-N3. Freezing tool.** (a) PyInstaller one-folder (recommended, simplest). (b) Nuitka (smaller and faster, slower and harder builds). Either adds an O15 entry, which needs a `needs-decision` issue.
- **D-N4. Windows code signing.** (a) Ship unsigned with a SmartScreen warning and checksums (free). (b) Buy a code-signing certificate (paid, so needs your approval). Recommended for 1.0: (a), and buy later if you share the build.
- **D-N5. Start-up shape.** (a) Launcher opens the system browser (recommended, no new library). (b) A desktop window through a webview library (needs an O15 entry).

## Open risks

- Arm64 CI runner availability and cost for a private repository.
- numpy, scipy and pyarrow inside a frozen bundle can be large and slow to start. Measure in B1.
- Keeping `erp_engine` free of third-party code (its rule) means the freezing tool sees only the stdlib there, which should be simple.
