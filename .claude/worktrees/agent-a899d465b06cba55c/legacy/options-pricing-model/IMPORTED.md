# Imported: options-pricing-model

- Source: https://github.com/adriandelicdesouza/options-pricing-model.git
- Ref: `main`
- Imported SHA: `5fe871c4b687b9c932c8cba016e53e1b725f39c1` (contains the required base `3605eae`)
- Import date: 2026-12-06
- Import method: `git subtree add` without `--squash`, so full history is kept
- Commit count: 73 commits in the source ref. They are reachable from the subtree merge commit `8884c77` (second parent, `git rev-list --count <merge>^2` = 73). `git log -- legacy/options-pricing-model` shows only the merge, because subtree imports keep the source commits' original, unprefixed paths.

## Planned destinations (docs/spec/09-migration-plan.md)

- `src/options_platform/` to `packages/options/`. Drops the empty backtesting, flow, portfolio and risk stubs. `web/` and `ui/` are ported to React pages, not kept.
- `src/nd_geometry/` to `packages/geometry/`. This is the base for the nd_geometry reconciliation.

No files are moved or deleted in this import. Extraction happens in later issues.
