"""Every adapter module records the date its source terms were checked (M2 criterion).

A new adapter that does not define ``TERMS_CHECKED`` fails here, so the check cannot be
skipped by accident.
"""

from __future__ import annotations

import importlib
from pathlib import Path

import pytest

ADAPTERS = Path(__file__).resolve().parents[2] / "src" / "platform_data" / "adapters"
MODULES = sorted(p.stem for p in ADAPTERS.glob("*.py") if p.stem != "__init__")


@pytest.mark.parametrize("name", MODULES)
def test_adapter_records_terms_checked(name: str) -> None:
    module = importlib.import_module(f"platform_data.adapters.{name}")
    assert hasattr(module, "TERMS_CHECKED"), f"{name} does not record TERMS_CHECKED"
    assert module.TERMS_CHECKED, f"{name} has an empty TERMS_CHECKED"
