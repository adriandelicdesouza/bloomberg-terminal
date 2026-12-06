"""dcf_core is a test oracle only: no app code or platform package may import it.

import-linter covers the platform packages (root pyproject.toml). `app/` is not a Python
package yet, so this text scan also covers app code and files the import graph misses.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
IMPORT_RE = re.compile(r"^\s*(?:from|import)\s+dcf_core(?:\.|\s|$)", re.MULTILINE)
SCANNED = [
    ROOT / "app",
    *(
        p / "src"
        for p in sorted((ROOT / "packages").iterdir())
        if p.name != "dcf-oracle"
    ),
]


def test_no_app_or_package_code_imports_dcf_core() -> None:
    offenders = []
    for base in SCANNED:
        if not base.exists():
            continue
        for path in base.rglob("*.py"):
            if IMPORT_RE.search(path.read_text(encoding="utf-8")):
                offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], f"dcf_core imported outside tests: {offenders}"
