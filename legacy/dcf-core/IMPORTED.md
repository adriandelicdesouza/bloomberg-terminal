# Imported: dcf-core

- Source: https://github.com/adriandelicdesouza/dcf-core.git
- Ref: `main` (v0.2.0)
- Imported SHA: a3eca07cb037f0cc4d920291bddbfa87ab9f0e4f
- Date: 2026-12-06
- Method: `git subtree add --prefix legacy/dcf-core <source> main` (no `--squash`; full history preserved)
- Source commit count: 22 (`git rev-list --count a3eca07`; `v2` is an ancestor of `main`, so its commits are included)
- Pre-import scan: no `.env` or key files, no blobs over 5 MB in tip or history; `scripts/check_forbidden.py` clean

## Planned destinations (docs/spec/09-migration-plan.md)

- `legacy/dcf-core/` -> `packages/dcf-oracle/` (v0.2.0)

Content is not moved here. Moving files into `packages/` is a separate issue. Deleting `legacy/dcf-core/` is a follow-up PR once its useful content has moved.

## Moved (#53)

- `dcf_core/` and `tests/*.py` moved with `git mv` to `packages/dcf-oracle/` (src and tests). The rest of this folder stays as history.
