"""RBAL pure calculation: gates, unavailable paths, shape, and limits."""

from datetime import date, timedelta
from decimal import Decimal as D

from app.api.routers.pf_rebalance import build_rebalance

AS_OF = date(2026, 12, 18)


def _closes(days, drift, vol, start_price=D(100)):
    """Weekday closes ending on AS_OF, with a steady drift and an alternating shock."""
    dates = []
    d = AS_OF
    while len(dates) < days:
        if d.weekday() < 5:
            dates.append(d)
        d -= timedelta(days=1)
    dates.reverse()
    out = {}
    price = start_price
    for n, day in enumerate(dates):
        step = drift + (vol if n % 2 == 0 else -vol)
        price = price * (D(1) + step)
        out[day] = price
    return out


def _book(**kw):
    base = {
        "holdings_usd": {"A": D("60000"), "B": D("40000")},
        "nav_usd": D("100000"),
        "usd_names": {"A"},
        "closes": {
            "A": _closes(420, D("0.0008"), D("0.01")),
            "B": _closes(420, D("0.0002"), D("0.004")),
        },
        "rf_annual": D("0.03"),
        "as_of": AS_OF,
    }
    base.update(kw)
    return build_rebalance(**base)


def test_returns_ok_shape_with_inputs_and_hash():
    out = _book()
    assert out["status"] == "ok"
    assert len(out["input_hash"]) == 64
    assert set(out["expected_returns"]) == {"A", "B"}
    assert all("source" in v for v in out["expected_returns"].values())
    names = [c["name"] for c in out["capped"]["changes"]]
    assert names == ["A", "B", "CASH"]
    assert out["cost_note"]["commission_total"] is None
    assert out["cost_note"]["trades"] >= 0


def test_proposal_never_breaks_turnover_cap_or_weight_cap():
    out = _book(max_weight=D("0.5"), turnover_cap=D("0.10"))
    capped = out["capped"]
    assert D(capped["turnover_one_way"]) <= D("0.10") + D("0.0001")
    for c in capped["changes"]:
        if c["name"] != "CASH":
            assert D(c["proposed"]) <= D("0.5") + D("0.0001")
            assert D(c["proposed"]) >= 0


def test_full_rebuild_is_separate_from_capped_view():
    out = _book(turnover_cap=D("0.05"))
    assert out["full_rebuild"]["status"] in {"improved", "no_improvement", "infeasible"}
    assert out["capped"] is not out["full_rebuild"]


def test_stale_prices_refused_with_reason():
    stale = _closes(420, D("0.0008"), D("0.01"))
    last = max(stale)
    old = {d - timedelta(days=30): v for d, v in stale.items()}
    out = _book(closes={"A": old, "B": _closes(420, D("0.0002"), D("0.004"))})
    assert out["status"] == "unavailable"
    assert "older than" in out["reason"]
    assert last > max(old)


def test_zero_nav_is_unavailable_not_guessed():
    out = _book(nav_usd=D(0))
    assert out["status"] == "unavailable"


def test_short_history_is_excluded_with_reason():
    short = {d: v for d, v in list(_closes(420, D("0.0008"), D("0.01")).items())[-100:]}
    out = _book(closes={"A": _closes(420, D("0.0008"), D("0.01")), "B": short})
    assert out["status"] == "ok"
    assert "B" in out["excluded"]
    assert set(out["expected_returns"]) == {"A"}


def test_holdout_reports_pass_or_fail_never_blank_when_available():
    out = _book()
    assert out["holdout"]["status"] in {"pass", "fail"}
    assert out["holdout"]["days"] == 126


def test_ok_money_accepts_plain_strings_and_val_dicts():
    from app.api.routers.pf_rebalance import _ok_money

    assert _ok_money("11427.46") == D("11427.46")
    assert _ok_money({"status": "ok", "value": "5"}) == D("5")
    assert _ok_money({"status": "unavailable", "reason": "no mark"}) is None
    assert _ok_money(None) is None
    assert _ok_money("not a number") is None


def test_chart_block_has_assets_portfolios_and_path():
    out = _book()
    chart = out["chart"]
    assert {a["name"] for a in chart["assets"]} == {"A", "B"}
    assert [p["label"] for p in chart["portfolios"]] == [
        "Now",
        "Within limits",
        "Full rebuild",
        "Equal weight",
    ]
    assert len(chart["path"]) == 5
    # The path starts at the current book and ends at the full rebuild.
    assert D(chart["path"][0]["turnover"]) == 0
    assert abs(D(chart["path"][-1]["sharpe"]) - D(out["full_rebuild"]["sharpe"])) < D(
        "0.01"
    )
    for a in chart["assets"]:
        assert D(a["vol"]) >= 0
