# Research: native binary distribution (#158)

Status: research only. No architecture change. Spec question: `docs/spec/02-architecture.md` "Open question: native binaries". Decision basis: D13 (runtime), O10 (Postgres 17), O15 (approved dependency set).

Research date: 2026-12-06.

## Questions from the spec

1. Can the API, worker and UI ship as one signed binary?
2. What replaces Postgres outside Docker (embedded Postgres, or SQLite with feature loss)?
3. How do updates work?
4. What would it take to drop the homeserver?

## Verified facts (with sources)

- **PyInstaller onefile** embeds the Python modules and support files in one executable. On start it extracts them into a `_MEIxxxxxx` temp folder, runs from there, and deletes the folder on exit. Crashes or kills leave the folder behind. Onefile starts more slowly than onedir. The build is tied to the OS and Python version; each target needs its own build host. Source: https://pyinstaller.org/en/stable/operating-mode.html
- **PyInstaller** 6.12.0 on PyPI lists Python 3.8 to 3.13 and Windows support. Python 3.14 betas are not supported. Source: https://pypi.python.org/pypi/PyInstaller (search snippet, not fully fetched).
- **Linux onefile** needs an executable temp location, because the bootloader runs code from it. Source: https://pyinstaller.org/en/v4.0/operating-mode.html (older docs).
- **Nuitka** compiles Python to C. Its `--onefile` wraps a standalone directory in a self-extracting binary. Build times are reported as several times longer than PyInstaller. These figures come from third-party posts (https://dev.to/il3ven/nuitka-vs-pyinstaller-distributing-a-python-application-3ah7, https://pydevtools.com/handbook/reference/nuitka.md) and are not checked against Nuitka's own docs. The Nuitka user manual index was fetched but did not show the relevant sections, so Nuitka onefile and asyncio/uvicorn behaviour is unverified.
- **pgserver** (PyPI) is an embedded PostgreSQL server for Python. Latest fetched version is 0.1.4 (2024-06-08). It bundles PostgreSQL 16.2 and pgvector, excludes PostGIS, supports Linux x86-64 (glibc 2.17+), macOS 10.9+ and Windows x86-64, and needs no admin rights. Source: https://pypi.org/project/pgserver/
- Other embedded options exist (`pgembed`, a fork of pgserver; `pixeltable-pgserver`; `pg0-embedded`; npm `embedded-postgres`). Maintenance status was not checked. Sources: https://pypi.org/project/pgembed/ , https://pypi.org/project/pg0-embedded/ , https://www.npmjs.com/package/embedded-postgres
- Antivirus products often flag PyInstaller executables as malware. Signing helps on Windows but is not a guaranteed fix. Windows OV/EV code-signing certificates cost roughly $200 to $700 per year (secondary source). Sources: https://groups.google.com/g/pyinstaller/c/wLCneDALnyY , https://discuss.python.org/t/pyinstaller-false-positive/43171.md
- macOS requires signing on Apple Silicon. Notarization of Python bundles has a record of failures on the Apple developer forums (https://developer.apple.com/forums/thread/755792). Notarized onefile builds add start-up delay (secondary source).

## Repo facts that constrain the answer

- O10 fixes Postgres 17 (`postgres:17-alpine` in Compose). pgserver bundles 16.2, so a bundled Postgres would differ in major version from the system of record. Using it needs a new decision.
- O15 is the approved dependency set. PyInstaller, Nuitka, pgserver and any signing tool are not in it. Adopting any of them needs a `needs-decision` issue first.
- D13 limits native binaries to an investigation. This report does not change D13.
- The spec's database is Postgres with procrastinate (D26) and Alembic migrations. Replacing it with SQLite would change the job queue, the migrations and the feature set. That is an architecture change, not a packaging change.
- GIS is a separate service reached by `GEO_BASE_URL`. A single binary does not remove that dependency.

## Verified vs opinion

Verified: PyInstaller onefile mechanics and the OS/Python tie-in; pgserver's version, platforms and bundled Postgres version; O10 and O15 contents; the GIS separation in the spec.

Opinion or unverified: Nuitka build-time and size comparisons; relative antivirus and notarization burden; whether FastAPI, uvicorn, procrastinate and psycopg bundle cleanly under either tool (not tested); maintenance health of pgserver forks.

## What a single binary would take

- One build per target OS and Python version, built on that OS. Only the homeserver's Linux x86-64 target is in scope today.
- The web UI must be built with Vite and served as static files from the API, as the spec already says.
- Postgres: either keep an external Postgres (the Compose `db` service or a host Postgres) and ship only API + worker + UI in the binary, or embed Postgres via pgserver. The first keeps O10. The second changes the version and the ops model.
- Alembic migrations and procrastinate schema setup must run from the binary. Not verified.
- Updates: the spec has no updater. Options are replacing the binary and running migrations on start, or keeping Compose image updates. Either needs a new decision.
- Signing: Linux needs none for the homeserver. A Windows or macOS client would need certificates and notarization, which the owner has not asked for.

## Dropping the homeserver

The homeserver hosts the Compose stack, the Cloudflare Tunnel, Tailscale and the Postgres container. A binary removes the need for Docker on the app host but not for Postgres, the tunnel or the GIS service. Dropping the homeserver therefore means moving Postgres and the tunnel elsewhere. That is a deployment decision outside this research.

## Recommendation

1. Do not build a single binary now. Keep the Compose model in D13/D14. The spec records no current problem that packaging solves.
2. If the owner wants a binary later, run a time-boxed spike, separate from the main work: PyInstaller onefile on Linux, API + worker + built UI, Postgres kept external. Success criteria: start, health check, migrations, a procrastinate job, and the UI served. Evaluate Nuitka only if the spike's startup time or size is unacceptable. Adding PyInstaller needs a `needs-decision` issue because it is not in O15.
3. Do not embed Postgres in a binary until the Postgres version question (O10 vs pgserver 16.2) is decided.
4. Do not open a Windows or macOS signing track without a separate request.

## Open items

- O10 vs bundled Postgres version (needs decision if embedding is ever pursued).
- O15 additions for PyInstaller, Nuitka or pgserver (needs-decision).
- Update mechanism (no spec entry).
- Verification of Nuitka docs and FastAPI/procrastinate bundling (not done here).
