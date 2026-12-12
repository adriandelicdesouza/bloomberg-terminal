"""Bare FRED IDs resolve to the registry, and observations are one per date (#600)."""

from __future__ import annotations

from types import SimpleNamespace

from app.api.routers.econ import latest_per_date, resolve_series


class FakeSession:
    def __init__(self, known: dict[str, str]) -> None:
        self.known = known

    def get(self, _model, key):
        return SimpleNamespace(id=key) if key in self.known else None


def test_bare_fred_id_resolves_to_the_prefixed_registry_row() -> None:
    s = FakeSession({"FRED:CPIAUCSL": "x"})
    assert resolve_series(s, "CPIAUCSL").id == "FRED:CPIAUCSL"


def test_an_exact_id_wins_and_unknown_ids_stay_unknown() -> None:
    s = FakeSession({"DGS10": "x", "FRED:DGS10": "y"})
    assert resolve_series(s, "DGS10").id == "DGS10"
    assert resolve_series(FakeSession({}), "NOPE") is None


def test_a_prefixed_id_is_not_prefixed_twice() -> None:
    assert resolve_series(FakeSession({}), "FRED:NOPE") is None


def test_one_observation_per_date_keeps_the_first_seen() -> None:
    rows = [
        SimpleNamespace(obs_date="2026-11-01", value="337.2", id=3),
        SimpleNamespace(obs_date="2026-11-01", value="337.1", id=2),
        SimpleNamespace(obs_date="2026-10-01", value="336.0", id=1),
    ]
    out = latest_per_date(rows)
    assert [r.obs_date for r in out] == ["2026-11-01", "2026-10-01"]
    assert out[0].value == "337.2"
