"""Fail if tracked files contain secrets or forbidden files.

Stdlib only. By default scans ``git ls-files``; pass paths to scan those
instead (used by the tests). Exit 0 when clean, 1 when any rule fires.

Matched values are never printed in full: only a short masked prefix.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent

# Environment variables whose literal value must not appear in tracked files.
# ND_SEC_USER_AGENT is the variable the backend actually reads.
SEC_ENV_VARS = ("SEC_USER_AGENT", "ND_SEC_USER_AGENT", "SEC_CONTACT")

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("private-key", re.compile(r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY-----")),
    (
        "github-token",
        re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    ),
    ("aws-access-key-id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("anthropic-key", re.compile(r"sk-ant-[A-Za-z0-9_\-]{20,}")),
]


def _mask(value: str) -> str:
    keep = min(4, len(value) // 4)
    return value[:keep] + "***"


def _tracked_files() -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files", "-z"],
        cwd=REPO_ROOT,
        check=True,
        capture_output=True,
    ).stdout.decode()
    return [REPO_ROOT / p for p in out.split("\0") if p]


def _display(path: Path) -> str:
    try:
        return str(path.resolve().relative_to(REPO_ROOT))
    except ValueError:
        return str(path)


def _forbidden_env_file(path: Path) -> bool:
    name = path.name
    is_env = name == ".env" or name.startswith(".env.")
    return is_env and not name.endswith(".example")


def _sec_literals() -> list[tuple[str, str]]:
    literals = []
    for var in SEC_ENV_VARS:
        value = os.environ.get(var, "").strip()
        if value:
            literals.append((f"env-literal:{var}", value))
    return literals


def scan(paths: list[Path]) -> list[str]:
    """Return human-readable findings ``path:line: [rule] detail``."""
    findings: list[str] = []
    literals = _sec_literals()

    for path in paths:
        shown = _display(path)
        if _forbidden_env_file(path):
            findings.append(
                f"{shown}:1: [tracked-env-file] environment file must not be tracked"
            )

        try:
            data = path.read_bytes()
        except OSError as exc:  # pragma: no cover - unreadable tracked file
            findings.append(f"{shown}:1: [read-error] {exc}")
            continue
        if b"\0" in data:  # binary
            continue

        text = data.decode("utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), start=1):
            for rule, pattern in PATTERNS:
                match = pattern.search(line)
                if match:
                    findings.append(
                        f"{shown}:{lineno}: [{rule}] matched {_mask(match.group(0))}"
                    )
            for rule, value in literals:
                if value in line:
                    findings.append(f"{shown}:{lineno}: [{rule}] matched ***")

    return findings


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    paths = [Path(a).resolve() for a in args] if args else _tracked_files()
    findings = scan(paths)
    for finding in findings:
        print(finding)
    if findings:
        print(f"check_forbidden: {len(findings)} finding(s)", file=sys.stderr)
        return 1
    print(f"check_forbidden: clean ({len(paths)} file(s) scanned)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
