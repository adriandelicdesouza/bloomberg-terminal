"""Decide which tests a pull request needs, from the files it changes.

CI runs the full suite only when a change could affect everything (CI config,
shared test helpers, dependency pins, or code no test can be matched to).
Otherwise it runs the package jobs whose package changed (or depends on one
that changed) and only the root test files that import the changed code.

Usage:
    python scripts/ci_plan.py --base origin/main [--github-output PATH]
    python scripts/ci_plan.py --full          # force the full suite

Output is JSON on stdout, and key=value lines when --github-output is given:
    full      "true" or "false"
    packages  JSON list of package directory names under packages/
    root      space-separated root test paths, or "tests" when full
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent

# Cheap, fast tests that run on every PR when a change could affect everything.
# The full suite runs only nightly (nightly.yml passes --full).
SMOKE_TESTS = (
    "tests/test_ci_plan.py",
    "tests/test_check_forbidden.py",
    "tests/test_check_engine_version.py",
)

# Changes here can affect every test, so they select the full suite.
FULL_PREFIXES = (
    ".github/",
    "scripts/",
    "tests/conftest.py",
    "tests/api/conftest.py",
    "tests/oracle/conftest.py",
)
FULL_NAMES = {
    "pytest.ini",
    "pyproject.toml",
    "requirements.txt",
    "setup.cfg",
    "conftest.py",
}
FULL_NAME_PREFIXES = ("requirements", "constraints")

# Files that cannot change a Python test result.
IGNORED_SUFFIXES = (".md", ".png", ".jpg", ".jpeg", ".svg", ".gif", ".txt", ".ico")
IGNORED_PREFIXES = ("app/web/", "docs/", "legacy/", "frontend/", "backend/frontend/")


def git_changed_files(base: str) -> list[str]:
    out = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD"],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    return [line.strip() for line in out.splitlines() if line.strip()]


def all_packages() -> list[str]:
    return sorted(
        p.name
        for p in (REPO / "packages").iterdir()
        if (p / "pyproject.toml").is_file()
    )


def import_names(package: str) -> set[str]:
    """Top-level import names a package provides (from src/<name>/ or its tests)."""
    src = REPO / "packages" / package / "src"
    names: set[str] = set()
    if src.is_dir():
        names.update(
            p.name for p in src.iterdir() if p.is_dir() and (p / "__init__.py").exists()
        )
    return names


def dependents(package: str) -> set[str]:
    """Packages that depend on `package`, by its directory name or its PyPI name."""
    needles = {package, f"platform-{package}", f"platform_{package.replace('-', '_')}"}
    found: set[str] = set()
    for other in all_packages():
        if other == package:
            continue
        text = (REPO / "packages" / other / "pyproject.toml").read_text(
            encoding="utf-8"
        )
        if any(re.search(rf"\b{re.escape(n)}\b", text) for n in needles):
            found.add(other)
    return found


def root_test_files() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "tests"],
        cwd=REPO,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.split()
    return [p for p in out if re.fullmatch(r"tests/(?:[^/]+/)*test_[^/]+\.py", p)]


def module_refs(relpath: str) -> tuple[str, str, str]:
    """Return (dotted module, dotted parent, file stem) for a Python source path."""
    no_ext = relpath[: -len(".py")]
    parts = no_ext.split("/")
    if parts[-1] == "__init__":
        parts = parts[:-1]
    dotted = ".".join(parts)
    parent = ".".join(parts[:-1])
    return dotted, parent, parts[-1]


def tests_importing(relpath: str, tests: list[str]) -> list[str]:
    dotted, parent, stem = module_refs(relpath)
    hits = []
    for test in tests:
        text = (REPO / test).read_text(encoding="utf-8", errors="replace")
        if relpath in text or dotted in text:
            hits.append(test)
        elif (
            parent
            and re.search(rf"\b{re.escape(parent)}\b", text)
            and re.search(rf"\b{re.escape(stem)}\b", text)
        ):
            hits.append(test)
    return hits


def plan(changed: list[str]) -> dict:
    reasons: list[str] = []

    def full(reason: str) -> dict:
        # Daytime PRs never run the full suite. A change that could affect
        # every test gets the smoke set here, and the nightly run (which
        # calls ci_plan with --full) covers everything.
        return {
            "full": False,
            "packages": [],
            "root": list(SMOKE_TESTS),
            "reasons": [reason + " (PR smoke set; full suite runs nightly)"],
        }

    if not changed:
        return full("no changed files detected")

    tests = root_test_files()
    packages: set[str] = set()
    root: set[str] = set()

    for path in changed:
        name = path.rsplit("/", 1)[-1]
        if (
            path.startswith(FULL_PREFIXES)
            or name in FULL_NAMES
            or name.startswith(FULL_NAME_PREFIXES)
        ):
            return full(f"{path} affects every test")
        if path.startswith(IGNORED_PREFIXES) or path.endswith(IGNORED_SUFFIXES):
            continue
        if path.startswith("packages/"):
            package = path.split("/")[1]
            packages.add(package)
            packages.update(dependents(package))
            # Root tests import the packages too, so match them by import name.
            for module in import_names(package):
                for test in tests:
                    text = (REPO / test).read_text(encoding="utf-8", errors="replace")
                    if re.search(rf"\b{re.escape(module)}\b", text):
                        root.add(test)
            continue
        if path.startswith("tests/") and path.endswith(".py"):
            if name.startswith("test_"):
                root.add(path)
                continue
            return full(f"{path} is a shared test helper")
        if path.endswith(".py") and not path.startswith("tests/"):
            hits = tests_importing(path, tests)
            if not hits:
                return full(f"no test matches {path}")
            root.update(hits)
            reasons.append(f"{path} -> {len(hits)} root test file(s)")
            continue
        return full(f"{path} is not mapped to tests")

    return {
        "full": False,
        "packages": sorted(packages),
        "root": sorted(root),
        "reasons": reasons or ["no test-relevant changes"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    parser.add_argument(
        "--base", help="git revision to diff against (merge-base is used)"
    )
    parser.add_argument("--full", action="store_true", help="force the full suite")
    parser.add_argument("--github-output", help="path to $GITHUB_OUTPUT")
    args = parser.parse_args(argv)

    if args.full or not args.base:
        result = {
            "full": True,
            "packages": all_packages(),
            "root": ["tests"],
            "reasons": ["forced full run" if args.full else "no base revision given"],
        }
    else:
        result = plan(git_changed_files(args.base))

    if args.github_output:
        with open(args.github_output, "a", encoding="utf-8") as fh:
            fh.write(f"full={'true' if result['full'] else 'false'}\n")
            fh.write(f"packages={json.dumps(result['packages'])}\n")
            fh.write(f"root={' '.join(result['root'])}\n")

    print(json.dumps(result, indent=2), file=sys.stderr)
    print(json.dumps({k: result[k] for k in ("full", "packages", "root")}))
    return 0


if __name__ == "__main__":
    os.chdir(REPO)
    raise SystemExit(main())
