# Release 1.0: native binaries for x64 and arm64

**Status: Proposed, picks approved by Adrian (2026-12-26).** Adrian chose the recommended option for each decision below. Before any build issue is worked, the D13 change ("Shipping native binaries is an investigation only") is recorded in `01-decisions.md` as a new dated decision, and the new packages are added to O15 (see [Dependencies](#dependencies)).

## Purpose

Ship the terminal as a native program that runs on a user's machine with no Docker, no homeserver and no hand-built Python environment. Release 1.0 is for Adrian's own machines first, then for anyone he chooses to share it with. The platform stays private (D13, "release private for now").

## Decisions (chosen by Adrian, 2026-12-26)

| ID | Question | Chosen | Consequence |
|---|---|---|---|
| D-N1 | Targets | Windows and Linux, x64 and arm64 | Four archives. macOS is out of 1.0 and can come later |
| D-N2 | Database in the binary | Embedded Postgres | Same schema and migrations. Bundle is larger, with a Postgres process started by the launcher. D13's "Postgres is the system of record" stays true |
| D-N3 | Freezing tool | PyInstaller, one-folder | Simplest path for FastAPI, SQLAlchemy, numpy, scipy. Nuitka is not used |
| D-N4 | Windows signing | Unsigned, with SHA-256 checksums | Free. SmartScreen warns on first run. No certificate purchase, so no paid service is activated |
| D-N5 | Start-up shape | Launcher opens the system browser | No webview library. The UI runs in the user's own browser on `127.0.0.1` |

## Assumptions

- **Platforms.** Windows and Linux, because Adrian's laptop runs Windows and the homeserver runs Linux.
- **Architectures.** x64 (`x86_64`) and arm64 (`aarch64`) on each platform.
- **Scope.** The FastAPI API, the scheduler/worker, and the built React UI. No change to the valuation, portfolio or forex rules.

## What changes from D13

| Area | Today (D13) | Release 1.0 |
|---|---|---|
| Distribution | Docker Compose on the homeserver | One archive per target: a folder with the program, its Python runtime and the static UI |
| Processes | API + one worker from Compose | The same two roles, started by one launcher as child processes on localhost |
| Database | Postgres 17 in Compose | Embedded Postgres 17 started by the launcher, data in the user's data directory |
| Forex bars | Parquet | Unchanged |
| UI | Static build served by the API | Unchanged: `app/web/dist` copied into the bundle |
| Network | Behind Cloudflare Access on the homeserver | Bound to `127.0.0.1` only, on a random free port. No tunnel route, no firewall change |

Nothing in the valuation, portfolio or research packages changes. `erp_engine` stays the only DCF path, and the golden-value rule is unaffected.

## Build design

1. **Launcher.** A small entry point in `app/launcher/`. It picks a free loopback port, starts embedded Postgres, runs migrations, starts the worker and the API, waits for `/health`, then opens the system browser at the terminal. On exit it stops the children in order.
2. **Freezing.** `pyinstaller` in one-folder mode, one spec file per target built from the same source. Python runtime, dependencies and the Postgres binaries sit in one folder.
3. **Static assets.** The React build is copied into the bundle, and the API serves it as it does today.
4. **Configuration.** Environment variables and a per-user config directory. No `.env` is read from the bundle. The defaults are `NOTIFY_OUTBOUND_ENABLED=0`, the AI runner disabled and the API adapter disabled.
5. **Secrets.** Provider keys (for example FRED) are read from the user's config directory. No key is ever placed in an archive.
6. **Data directory.** `%LOCALAPPDATA%\BloombergTerminal` on Windows and `~/.local/share/bloomberg-terminal` on Linux. Upgrades keep it.

## Build and CI

- **One native runner per target.** PyInstaller cannot cross-compile, so each target builds on its own runner: `windows-x64`, `windows-arm64`, `ubuntu-x64`, `ubuntu-arm64`. Arm64 runner availability and cost for this private repository are checked before the B3 issue is written.
- **Workflow.** A new `release.yml` runs on version tags only. It runs the full gates from `08-testing-and-ci.md` first, then builds each target, then smoke-tests each bundle.
- **Smoke test.** Start the bundle, wait for `/health`, load `/`, check that the listener is loopback-only, stop it, and check that no child process remains.
- **Artifacts.** `terminal-1.0.0-windows-x64.zip`, `terminal-1.0.0-windows-arm64.zip`, `terminal-1.0.0-linux-x64.tar.gz`, `terminal-1.0.0-linux-arm64.tar.gz`, each with a `.sha256` file. A release is a draft until Adrian publishes it.
- **Clean up.** Per the workspace rules, build folders and caches are removed after each build. Scratch builds never run on the homeserver outside `/home/user/scratch/<task>/`.

## Signing and updates

- **Windows.** Unsigned for 1.0 (D-N4). Users see a SmartScreen warning and can verify the SHA-256 file. Signing is a later decision and would need Adrian's approval before any purchase.
- **Linux.** Archives with checksums. No signing.
- **Updates.** Not in 1.0. Users download the next archive. An in-app update check is a later milestone.

## Dependencies

These need O15 entries. Adrian approved the picks, so the entries are added in the B0 PR, and each package's exact name and version is confirmed in B1 before it is pinned:

- `pyinstaller` (build-only, not in the runtime bundle's requirements).
- An embedded Postgres 17 distribution for Windows and Linux, x64 and arm64. The package is chosen in B1 after its licence and its arm64 Windows support are checked. If no suitable package exists, B2 stops and returns to Adrian.

No webview package is added (D-N5).

## Milestones

| Step | Work | Exit |
|---|---|---|
| B0 | Record D-N1 to D-N5 as a dated decision in `01-decisions.md`, amend D13, add the O15 entries | Merged PR |
| B1 | Launcher and PyInstaller spike on `linux-x64`, which is the M6 research spike. Pick and pin the embedded Postgres package | Bundle starts, serves `/health` and the UI on localhost, Postgres starts and stops cleanly |
| B2 | Embedded Postgres wired into the bundle, migrations run on a clean data directory, portfolio and valuation flows checked | Clean-profile run completes the flows |
| B3 | `release.yml` for all four targets, smoke tests, checksums | Four archives built from a tag, all smoke tests pass |
| B4 | Install notes, known limitations, Adrian runs each archive on his own machines | Adrian confirms each target runs |

## Tests required

- Smoke test per target (start, `/health`, UI load, loopback-only listener, clean shutdown with no orphan child processes).
- Golden values and P&L reconciliation tests pass against the bundled code, unchanged.
- The archive contains no `.env` file and no key file. `scripts/check_forbidden.py` is extended to scan the archive contents.
- A test that the outbound switches are off by default in the bundle.
- A test that the launcher binds no non-loopback address.

## Out of scope for 1.0

- macOS builds (D-N1).
- Public or multi-user release.
- Auto-update and signing.
- Hosting the bundle on the homeserver or behind Cloudflare.
- Any new data source or any Python dependency beyond the entries under [Dependencies](#dependencies).

## Open risks

- Embedded Postgres inside a PyInstaller bundle on Windows arm64 is the least proven part. B1 checks it first, before B2 starts.
- numpy, scipy and pyarrow inside a frozen bundle can be large and slow to start. B1 measures size and start-up time.
- Arm64 CI runners for a private repository may cost minutes or be unavailable. Checked before B3.
