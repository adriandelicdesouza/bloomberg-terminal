"""The CI planner picks the narrowest safe test scope for a change."""

import importlib.util
from pathlib import Path

import pytest

_SPEC = importlib.util.spec_from_file_location(
    "ci_plan", Path(__file__).resolve().parent.parent / "scripts" / "ci_plan.py"
)
ci_plan = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(ci_plan)


def test_docs_only_change_runs_no_tests():
    result = ci_plan.plan(["docs/spec/01-decisions.md"])
    assert result["full"] is False
    assert result["root"] == []
    assert result["packages"] == []


def test_app_module_runs_only_the_root_tests_that_import_it():
    result = ci_plan.plan(["app/api/db/fx_daily.py"])
    assert result["full"] is False
    assert "tests/test_fx_daily_db.py" in result["root"]
    assert "tests/test_stock_lookup.py" not in result["root"]


def test_package_change_runs_the_package_and_its_dependents():
    result = ci_plan.plan(["packages/options/src/options_platform/pricing/bsm.py"])
    assert result["full"] is False
    assert "options" in result["packages"]
    assert "geometry" in result["packages"]  # geometry depends on options
    assert "engine" not in result["packages"]


def test_changed_test_file_runs_itself():
    result = ci_plan.plan(["tests/test_fx_read_routes.py"])
    assert result["root"] == ["tests/test_fx_read_routes.py"]


@pytest.mark.parametrize(
    "changed",
    [
        [".github/workflows/tests.yml"],
        ["pytest.ini"],
        ["requirements.txt"],
        ["tests/conftest.py"],
        ["tests/synthetic_facts.py"],
        ["scripts/ci_plan.py"],
        ["app/api/" + "zzz_unmatched" + "_module_qx7.py"],
        [],
    ],
)
def test_risky_or_unmatched_change_runs_smoke_set_on_pr(changed):
    # Daytime PRs never run the full suite; the nightly run covers it.
    result = ci_plan.plan(changed)
    assert result["full"] is False
    assert result["root"] == list(ci_plan.SMOKE_TESTS)
    assert result["packages"] == []


def test_forced_full_run_is_nightly_only():
    result = ci_plan.plan([".github/workflows/ci.yml"])
    assert result["full"] is False
    full = ci_plan.all_packages()
    assert full  # sanity: packages exist for the nightly path
