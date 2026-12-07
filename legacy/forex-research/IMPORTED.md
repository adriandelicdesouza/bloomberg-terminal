# Imported: forex-research

- Source: https://github.com/adriandelicdesouza/forex-research.git
- Source ref: `main`
- Imported SHA: `9d433606a44a6c8f059a27b822917fa0ac5d9ab6` (merge of `shelve-4ce0a52` into `main`, D46)
- Import date: 2026-12-07
- Source commit count (reachable from imported SHA): 22
- Import method: `git subtree add --prefix legacy/forex-research https://github.com/adriandelicdesouza/forex-research.git main` (no `--squash`, full history preserved)
- Full history: the import is a subtree merge commit, so the source commits are reached through its second parent (`git log <merge>^2`). `git log -- legacy/forex-research` shows only the merge, as for the other IMPORTED.md imports.

The import was taken from the GitHub remote only. The local checkout in `~/forex-research` has uncommitted changes to `app/main.py`, `app/static/*` and `fxdata/{cli,dukascopy}.py`, plus untracked `practice/` and paper, replay, backtest and markup pages. None of that is imported (O8).

The shelve commit `4ce0a52` ("Shelve forex project; add projection design and setup MC diagnostics") is included through the merge. It was pushed to `shelve-4ce0a52` and merged into `main` on the forex-research remote.

Pre-import scan of the merged tree and full history: no blobs over 5 MB, no `.env` or key files, no secret-pattern matches.

## Planned destinations (docs/spec/09-migration-plan.md)

| Legacy path | Destination | Notes |
|---|---|---|
| `legacy/forex-research/{fxdata,research,tests,config,ledger}` | `packages/forex/` | A new pyproject, since the repo has none. The `app/` chart and pages are ported to React |

Content is not moved here. Moving files into `packages/` is a separate issue. Deleting `legacy/forex-research/` is a follow-up PR once its useful content has moved.
