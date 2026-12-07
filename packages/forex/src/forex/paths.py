"""Filesystem locations for forex data, ledger and reports.

Defaults match the layout of the shelved forex-research repo, rooted at this package.
Override with FOREX_DATA_DIR and FOREX_LEDGER_PATH.
"""

import os
from pathlib import Path

PKG_ROOT = Path(__file__).resolve().parents[2]  # packages/forex
DATA_DIR = Path(os.environ.get("FOREX_DATA_DIR", PKG_ROOT / "data"))
LEDGER_PATH = Path(
    os.environ.get("FOREX_LEDGER_PATH", PKG_ROOT / "ledger" / "runs.jsonl")
)
