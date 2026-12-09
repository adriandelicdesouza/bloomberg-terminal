"""ECO dashboard groups: the lists are consistent with the economics seed (no DB needed)."""

from __future__ import annotations

from platform_data.economics import SERIES_SEED

from app.api.routers.econ import GROUPS

ALLOWED_FORMATS = {"pct", "count", "ratePct", "price"}


def test_every_group_series_is_in_the_seed() -> None:
    seeded = {s.id for s in SERIES_SEED}
    for key, _label, members in GROUPS:
        for series_id, fmt in members:
            assert series_id in seeded, f"{key}: {series_id} is not in SERIES_SEED"
            assert fmt in ALLOWED_FORMATS, f"{key}: {series_id} has format {fmt}"


def test_six_tabs_in_spec_order() -> None:
    assert [label for _k, label, _m in GROUPS] == [
        "Inflation",
        "Labour",
        "Growth",
        "Energy",
        "Canada",
        "Markets",
    ]


def test_no_series_appears_in_two_groups() -> None:
    ids = [sid for _k, _l, members in GROUPS for sid, _f in members]
    assert len(ids) == len(set(ids))


def test_dashboard_with_no_ok_rows_is_unavailable(monkeypatch) -> None:
    # Regression: _indicator_row returns Val models, not dicts. The dashboard
    # must read .status, otherwise every /dashboards/{group} call returns 500.
    from app.api.routers import econ
    from app.api.val_str import missing

    monkeypatch.setattr(
        econ,
        "_indicator_row",
        lambda _s, sid, fmt: {"series_id": sid, "last": missing("no data")},
    )
    key, label, _members = econ.GROUPS[0]
    body = econ.dashboard(key, session=None)
    assert body["status"] == "unavailable"
    assert body["group"] == key
    assert body["label"] == label
