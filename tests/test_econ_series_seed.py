"""econ.series seed (issue #77): migration 0008 rows match SERIES_SEED.

Pure parity check, no database. The migration is applied to a real Postgres by hand
(see the PR), because the shared throwaway database is stamped by another branch.
"""

import importlib.util
from pathlib import Path

from platform_data.economics import SERIES_SEED

MIGRATION = (
    Path(__file__).resolve().parents[1]
    / "app"
    / "migrations"
    / "versions"
    / "0008_econ_series_seed.py"
)


def _seed_rows():
    spec = importlib.util.spec_from_file_location("seed_migration", MIGRATION)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.SEED_ROWS


def test_migration_rows_match_seed_list() -> None:
    expected = sorted(
        (s.id, s.title, s.frequency, s.units, s.seasonal_adjustment, s.source)
        for s in SERIES_SEED
    )
    assert sorted(_seed_rows()) == expected
