"""Make the shared offline fixtures in tests/ importable from this subfolder."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
