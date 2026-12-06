"""Fail if engine golden values can change without a version bump.

Rule (docs/spec/08-testing-and-ci.md, golden-file policy): if a PR changes
``packages/engine/src/**`` or ``packages/engine/tests/golden/**``, then
``ENGINE_VERSION`` or at least one ``MODULE_VERSIONS`` entry in
``packages/engine/src/erp_engine/version.py`` must differ from the base ref.

Stdlib only. The base ref is ``--base``, else ``origin/$GITHUB_BASE_REF`` when
run in a pull request, else ``origin/main``. Versions are read from git blobs
with ``ast``, so the working tree is never imported or executed.

Exit 0 when the rule holds (or nothing relevant changed), 1 when it is broken,
2 on usage or git errors.
"""

from __future__ import annotations

import argparse
import ast
import os
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

VERSION_FILE = "packages/engine/src/erp_engine/version.py"
WATCHED_PREFIXES = (
    "packages/engine/src/",
    "packages/engine/tests/golden/",
)


class GitError(RuntimeError):
    pass


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", *args],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    if proc.returncode != 0:
        raise GitError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def _default_base() -> str:
    base_ref = os.environ.get("GITHUB_BASE_REF", "").strip()
    return f"origin/{base_ref}" if base_ref else "origin/main"


def changed_files(repo: Path, base: str, head: str = "HEAD") -> list[str]:
    """Paths changed between the merge-base of ``base`` and ``head``."""
    out = _git(repo, "diff", "--name-only", "-z", f"{base}...{head}")
    return [p for p in out.split("\0") if p]


def read_versions(source: str) -> tuple[str | None, dict[str, str]]:
    """Return ``(ENGINE_VERSION, MODULE_VERSIONS)`` parsed from source text."""
    engine: str | None = None
    modules: dict[str, str] = {}
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.Assign):
            targets = [t.id for t in node.targets if isinstance(t, ast.Name)]
            value = node.value
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            targets = [node.target.id]
            value = node.value
        else:
            continue
        if "ENGINE_VERSION" in targets and isinstance(value, ast.Constant):
            engine = str(value.value)
        if "MODULE_VERSIONS" in targets and isinstance(value, ast.Dict):
            modules = _dict_of_str(value)
    return engine, modules


def _dict_of_str(node: ast.Dict) -> dict[str, str]:
    result: dict[str, str] = {}
    for key, value in zip(node.keys, node.values, strict=True):
        if isinstance(key, ast.Constant) and isinstance(value, ast.Constant):
            result[str(key.value)] = str(value.value)
    return result


def _blob(repo: Path, ref: str) -> str | None:
    """Contents of VERSION_FILE at ``ref``, or None when absent."""
    proc = subprocess.run(
        ["git", "show", f"{ref}:{VERSION_FILE}"],
        cwd=repo,
        capture_output=True,
        text=True,
        check=False,
    )
    return proc.stdout if proc.returncode == 0 else None


def check(repo: Path, base: str, head: str = "HEAD") -> list[str]:
    """Return problems found; an empty list means the check passes."""
    changed = changed_files(repo, base, head)
    watched = [p for p in changed if p.startswith(WATCHED_PREFIXES)]
    if not watched:
        return []

    base_src = _blob(repo, base)
    head_src = _blob(repo, head)
    if head_src is None:
        return [f"{VERSION_FILE} is missing at {head}"]
    head_engine, head_modules = read_versions(head_src)
    if base_src is None:
        # Version file introduced by this change: nothing to compare against.
        return []
    base_engine, base_modules = read_versions(base_src)

    if head_engine != base_engine:
        return []
    for module, version in head_modules.items():
        if base_modules.get(module) != version:
            return []

    shown = "\n  ".join(watched[:20])
    more = f"\n  ... and {len(watched) - 20} more" if len(watched) > 20 else ""
    return [
        f"{len(watched)} engine golden/source file(s) changed without a version bump:"
        f"\n  {shown}{more}\n"
        f"Bump ENGINE_VERSION or the matching MODULE_VERSIONS entry in {VERSION_FILE}."
    ]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default=None, help="base ref to diff against")
    parser.add_argument("--head", default="HEAD", help="head ref (default HEAD)")
    parser.add_argument(
        "--repo", type=Path, default=REPO_ROOT, help="repository root (tests)"
    )
    args = parser.parse_args(argv)
    base = args.base or _default_base()
    try:
        problems = check(args.repo, base, args.head)
    except (GitError, SyntaxError, OSError) as exc:
        print(f"check_engine_version: error: {exc}", file=sys.stderr)
        return 2
    if problems:
        for problem in problems:
            print(f"check_engine_version: {problem}", file=sys.stderr)
        return 1
    print(f"check_engine_version: ok (base {base})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
