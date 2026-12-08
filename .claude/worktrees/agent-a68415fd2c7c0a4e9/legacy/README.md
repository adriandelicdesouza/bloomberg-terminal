# legacy/

Temporary landing area for history-preserving imports of other repositories
(`git subtree add` without `--squash`). Each import lives in `legacy/<repo>/`.

- Code moves out of `legacy/` into `packages/` or `app/` with `git mv`, so
  `git log --follow` keeps the history.
- Each repository is removed from here once its code has been extracted.
- `legacy/` is excluded from CI and from ruff (see the root `pyproject.toml`).
