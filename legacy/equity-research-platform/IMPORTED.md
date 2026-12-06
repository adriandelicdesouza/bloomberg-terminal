# Imported: equity-research-platform

Imported into this repository with full history (no squash) as part of issue #44
(M0 history-preserving imports, see docs/spec/09-migration-plan.md).

- Source: https://github.com/adriandelicdesouza/equity-research-platform.git
- Source ref: `m2-ingestion`
- Imported SHA: `6a38f12192306ef2a7d96486d49941c59339a44f`
- Import date: 2026-12-06
- Source commit count (reachable from imported SHA): 63
- Import method: subtree add with prefix `legacy/equity-research-platform` from the source ref above, without squash

The source history was rewritten for privacy upstream, so this import was taken
from the GitHub remote only, not from a local checkout.

## Planned destinations (from docs/spec/09-migration-plan.md)

| Legacy path | Destination | Notes |
|---|---|---|
| `legacy/equity-research-platform/engine/` | `packages/engine/` | src, tests, golden, fixtures, reference. Keep `version.py`. Merge the root import-linter contracts that guard the reference |
| `legacy/equity-research-platform/backend/src/erp_backend/ingestion/` | `packages/data/src/data/sec/` | SEC client, User-Agent validation, archive, parse. Ported to the platform schema |
| `legacy/equity-research-platform/backend/alembic/` | `app/migrations/` (patterns only) | Procrastinate frozen SQL reused if O4 is approved |
| `legacy/equity-research-platform/infra/` | `infra/` | Compose base and overlays, env examples, healthchecks |

Once a repo's useful content has moved, a follow-up PR deletes `legacy/equity-research-platform/`.
The history stays reachable through the subtree merge commit.
