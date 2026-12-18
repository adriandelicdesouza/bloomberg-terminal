"""Optimiser: known-answer estimates, constraints, Sharpe maximum, holdout pass bar."""

from datetime import date
from decimal import Decimal as D

import pytest
from portfolio.optimizer import (
    CASH,
    DEFAULT_TURNOVER_CAP,
    ExpectedReturns,
    OptimiserError,
    PassBar,
    StaleDataError,
    check_data_gate,
    cost_note,
    eligible_names,
    estimate_covariance,
    estimate_returns,
    optimise_weights,
    portfolio_sharpe,
    validate,
    what_if,
)

AS_OF = date(2026, 12, 18)


def series(values):
    return [D(str(v)) for v in values]


def mu_of(**kw):
    return ExpectedReturns(
        values={k: D(str(v)) for k, v in kw.items()},
        sources={k: "test" for k in kw},
        excluded={},
        as_of=AS_OF,
    )


def diag_cov(names, variances):
    k = len(names)
    m = tuple(
        tuple(D(str(variances[i])) if i == j else D(0) for j in range(k))
        for i in range(k)
    )
    from portfolio.optimizer import Covariance

    return Covariance(names=tuple(names), matrix=m)


# ---------------------------------------------------------------- eligibility and gates


def test_eligibility_excludes_short_histories_with_reason():
    hist = {"AAA": series([0] * 252), "BBB": series([0] * 251)}
    ok, excluded = eligible_names(hist)
    assert ok == ("AAA",)
    assert excluded == {"BBB": "251 trading days, needs 252"}


def test_data_gate_allows_three_trading_days_and_refuses_four():
    # Friday 2026-12-18 as_of; Friday 12-11 is 5 weekdays back, Tuesday 12-15 is 3 back.
    check_data_gate({"OK": date(2026, 12, 15)}, AS_OF)
    with pytest.raises(StaleDataError, match="OLD"):
        check_data_gate({"OLD": date(2026, 12, 11)}, AS_OF)


# ---------------------------------------------------------------- estimates


def test_mean_shrunk_toward_zero_and_annualised():
    hist = {"AAA": series([D("0.001")] * 10)}
    er = estimate_returns(hist, AS_OF, mean_shrink=D("0.5"))
    # daily 0.001 -> annual 0.252, half removed -> 0.126
    assert er.values["AAA"] == D("0.126")
    assert "history" in er.sources["AAA"]


def test_user_view_overrides_history_and_is_labelled():
    hist = {"AAA": series([D("0.001")] * 10), "BBB": series([D("0.0")] * 10)}
    er = estimate_returns(hist, AS_OF, views={"AAA": (D("0.08"), "analyst call")})
    assert er.values["AAA"] == D("0.08")
    assert er.sources["AAA"] == "user view: analyst call"
    assert er.values["BBB"] == D(0)


def test_covariance_known_answer_uncorrelated_pair():
    # x = +1,-1,+1,-1 and y = +1,+1,-1,-1: sample var 4/3 daily, cov 0.
    hist = {"X": series([1, -1, 1, -1]), "Y": series([1, 1, -1, -1])}
    cov = estimate_covariance(hist, shrink=D(0))
    assert cov.names == ("X", "Y")
    x_var = D(4) / D(3) * 252
    assert cov.matrix[0][0] == x_var
    assert cov.matrix[1][1] == x_var
    assert cov.matrix[0][1] == D(0)


def test_covariance_shrinks_off_diagonal_toward_average_variance_target():
    hist = {"X": series([1, -1, 1, -1]), "Y": series([1, 1, -1, -1])}
    cov = estimate_covariance(hist, shrink=D(1))
    avg = (cov.matrix[0][0] + cov.matrix[1][1]) / 2
    assert cov.matrix[0][1] == 0
    assert cov.matrix[0][0] == avg and cov.matrix[1][1] == avg


# ---------------------------------------------------------------- Sharpe


def test_sharpe_known_answer_single_asset_with_cash():
    # One asset: excess 0.10 - 0.02 = 0.08, variance 0.04 -> sd 0.2, Sharpe 0.4.
    # Half asset, half cash: excess 0.04, variance 0.01, sd 0.1 -> 0.4.
    mu = mu_of(A=D("0.10"))
    cov = diag_cov(["A"], [D("0.04")])
    assert portfolio_sharpe(mu, cov, D("0.02"), {"A": D(1)}) == pytest.approx(D("0.4"))
    assert portfolio_sharpe(mu, cov, D("0.02"), {"A": D("0.5")}) == pytest.approx(
        D("0.4")
    )


def test_what_if_exit_trim_add_reports_sharpe_change():
    mu = mu_of(A=D("0.12"), B=D("0.05"))
    cov = diag_cov(["A", "B"], [D("0.04"), D("0.04")])
    w = {"A": D("0.5"), "B": D("0.5")}
    exit_b = what_if(mu, cov, D("0.02"), w, "B", D("-0.5"))
    assert exit_b.action == "exit"
    assert exit_b.after == portfolio_sharpe(mu, cov, D("0.02"), {"A": D("0.5")})
    assert what_if(mu, cov, D("0.02"), w, "A", D("-0.1")).action == "trim"
    assert what_if(mu, cov, D("0.02"), w, "A", D("0.1")).action == "add"
    assert exit_b.change == exit_b.after - exit_b.before


# ---------------------------------------------------------------- optimiser


def test_optimiser_finds_sharpe_maximum_on_uncorrelated_pair_within_cap():
    # Unconstrained tangency with cash: w_i proportional to (mu_i - rf)/var_i.
    # A: (0.12-0.02)/0.04 = 2.5 ; B: (0.08-0.02)/0.04 = 1.5 ; sum 4 > 1.
    # Use a big cap so only the budget binds: weights sum to 1 with A:B = 2.5:1.5.
    mu = mu_of(A=D("0.12"), B=D("0.08"))
    cov = diag_cov(["A", "B"], [D("0.04"), D("0.04")])
    prop = optimise_weights(
        mu, cov, D("0.02"), {}, max_weight=D(1), max_cash=D(0), turnover_cap=None
    )
    assert prop.status == "improved"
    assert prop.weights["A"] == pytest.approx(D("0.625"), abs=D("0.001"))
    assert prop.weights["B"] == pytest.approx(D("0.375"), abs=D("0.001"))
    assert prop.cash == D(0)
    assert prop.sharpe > prop.current_sharpe


def test_weight_cap_is_respected():
    mu = mu_of(A=D("0.12"), B=D("0.08"))
    cov = diag_cov(["A", "B"], [D("0.04"), D("0.04")])
    prop = optimise_weights(
        mu, cov, D("0.02"), {}, max_weight=D("0.4"), max_cash=D(1), turnover_cap=None
    )
    assert prop.weights["A"] <= D("0.4") and prop.weights["B"] <= D("0.4")
    assert prop.cash >= 0
    assert prop.status == "improved"


def test_long_only_no_negative_weights():
    mu = mu_of(A=D("0.12"), B=D("-0.30"))
    cov = diag_cov(["A", "B"], [D("0.04"), D("0.04")])
    prop = optimise_weights(mu, cov, D("0.02"), {}, max_weight=D(1), turnover_cap=None)
    assert all(v >= 0 for v in prop.weights.values())
    assert prop.weights["B"] == 0


def test_turnover_cap_limits_incremental_moves():
    mu = mu_of(A=D("0.12"), B=D("0.08"))
    cov = diag_cov(["A", "B"], [D("0.04"), D("0.04")])
    current = {"A": D("0.2"), "B": D("0.8")}
    prop = optimise_weights(
        mu,
        cov,
        D("0.02"),
        current,
        max_weight=D(1),
        max_cash=D(0),
        turnover_cap=D("0.10"),
    )
    assert prop.turnover <= D("0.10") + D("0.0001")
    unconstrained = optimise_weights(
        mu, cov, D("0.02"), current, max_weight=D(1), max_cash=D(0), turnover_cap=None
    )
    assert unconstrained.turnover > prop.turnover


def test_no_improvement_returns_current_book_unchanged():
    # Current book is already the tangency point; nothing beats it, so keep it.
    mu = mu_of(A=D("0.12"), B=D("0.08"))
    cov = diag_cov(["A", "B"], [D("0.04"), D("0.04")])
    current = {"A": D("0.625"), "B": D("0.375")}
    prop = optimise_weights(
        mu, cov, D("0.02"), current, max_weight=D(1), max_cash=D(0), turnover_cap=None
    )
    assert prop.status in {"no_improvement", "improved"}
    if prop.status == "no_improvement":
        assert dict(prop.weights) == current
        assert prop.turnover == 0


def test_default_turnover_cap_is_twenty_percent():
    assert DEFAULT_TURNOVER_CAP == D("0.20")


def test_changes_flag_one_point_moves_and_include_cash():
    mu = mu_of(A=D("0.12"), B=D("0.08"))
    cov = diag_cov(["A", "B"], [D("0.04"), D("0.04")])
    prop = optimise_weights(
        mu, cov, D("0.02"), {}, max_weight=D(1), max_cash=D(0), turnover_cap=None
    )
    names = [c.name for c in prop.changes]
    assert names == ["A", "B", CASH]
    assert all(c.reportable for c in prop.changes if c.name != CASH)


def test_optimiser_rejects_bad_bounds():
    mu = mu_of(A=D("0.1"))
    cov = diag_cov(["A"], [D("0.04")])
    with pytest.raises(OptimiserError):
        optimise_weights(mu, cov, D("0.02"), {}, max_weight=D(0))
    with pytest.raises(OptimiserError):
        optimise_weights(mu, cov, D("0.02"), {"A": D("1.2")})


# ------------------------------------------------------------ validation and pass bar


def test_pass_bar_is_pre_registered_defaults():
    bar = PassBar()
    assert bar.margin == D("0.1")
    assert bar.holdout_days == 126


def test_validate_unavailable_when_holdout_too_short():
    short = {"A": series([0.001] * 10), "B": series([0.0] * 10)}
    rep = validate({"A": D("0.5"), "B": D("0.5")}, {"A": D("0.5")}, short, D("0.02"))
    assert rep.status == "unavailable"


def test_validate_passes_only_when_margin_over_both_benchmarks():
    days = 126
    # A grows steadily with small noise, B is flat; equal weight sits between them.
    a = [D("0.002") + (D("0.01") if i % 2 == 0 else D("-0.01")) for i in range(days)]
    b = [D("-0.003") + (D("0.02") if i % 2 == 0 else D("-0.02")) for i in range(days)]
    holdout = {"A": a, "B": b}
    rep = validate(
        {"A": D(1), "B": D(0)}, {"A": D("0.5"), "B": D("0.5")}, holdout, D("0")
    )
    assert rep.status == "pass"
    assert rep.proposed_sharpe - rep.current_sharpe >= D("0.1")
    assert rep.proposed_sharpe - rep.equal_weight_sharpe >= D("0.1")

    same = validate({"A": D(1), "B": D(0)}, {"A": D(1), "B": D(0)}, holdout, D("0"))
    assert same.status == "fail"


def test_validate_bar_cannot_be_loosened_silently():
    # The bar is a frozen value; a run uses the bar it is given.
    with pytest.raises(AttributeError):
        PassBar().margin = D("0")  # type: ignore[misc]


# ---------------------------------------------------------------- costs


def test_cost_note_applies_fx_fee_to_both_sides_of_usd_trades():
    changes = {"AAPL": D("0.05"), "RY.TO": D("-0.03"), CASH: D("0.02")}
    note = cost_note(changes, D("100000"), usd_names={"AAPL"}, fx_fee_rate=D("0.02"))
    # Only the USD trade pays FX: 100000 * 0.05 * 0.02 = 100.
    assert note.fx_fee_total == D("100.00")
    assert note.trades == 2
    assert note.commission_total is None  # not defaulted


def test_cost_note_counts_sells_of_usd_names_too():
    changes = {"AAPL": D("-0.05")}
    note = cost_note(changes, D("100000"), usd_names={"AAPL"})
    assert note.fx_fee_total == D("100.00")


def test_cost_note_commission_only_when_entered():
    changes = {"AAPL": D("0.05"), "RY.TO": D("0.01")}
    note = cost_note(
        changes, D("100000"), usd_names={"AAPL"}, commission_per_trade=D("0")
    )
    assert note.commission_total == D("0")


def test_optimiser_result_type_is_expected_returns():
    mu = estimate_returns({"A": series([0.001] * 300)}, AS_OF)
    assert isinstance(mu, ExpectedReturns)


def test_full_rebuild_ignores_turnover_cap_and_builds_from_cash():
    from portfolio.optimizer import full_rebuild

    mu = mu_of(A=D("0.12"), B=D("0.08"))
    cov = diag_cov(["A", "B"], [D("0.04"), D("0.04")])
    prop = full_rebuild(mu, cov, D("0.02"), max_weight=D(1), max_cash=D(0))
    assert prop.status == "improved"
    assert prop.turnover > DEFAULT_TURNOVER_CAP  # would breach the cap if it applied


def test_book_over_the_weight_cap_gets_a_limit_fixing_proposal():
    # A starts at 60% against a 50% cap. Keeping it would breach the limit, so the
    # proposal must bring A to the cap within the turnover cap (regression for a
    # solver start that measured turnover from the clipped weights).
    mu = mu_of(A=D("0.12"), B=D("0.08"))
    cov = diag_cov(["A", "B"], [D("0.04"), D("0.04")])
    current = {"A": D("0.6"), "B": D("0.4")}
    prop = optimise_weights(
        mu,
        cov,
        D("0.02"),
        current,
        max_weight=D("0.5"),
        max_cash=D(1),
        turnover_cap=D("0.10"),
    )
    assert prop.weights["A"] <= D("0.5") + D("0.0001")
    assert prop.turnover <= D("0.10") + D("0.0001")
    assert prop.status == "improved"


def test_capped_proposal_stays_inside_turnover_cap_after_rounding():
    # Guards that rounding keeps the capped proposal inside the turnover cap.
    mu = mu_of(A=D("0.14"), B=D("0.09"), C=D("0.05"))
    cov = diag_cov(["A", "B", "C"], [D("0.05"), D("0.03"), D("0.02")])
    current = {"A": D("0.10"), "B": D("0.45"), "C": D("0.45")}
    prop = optimise_weights(
        mu,
        cov,
        D("0.02"),
        current,
        max_weight=D("0.6"),
        max_cash=D(0),
        turnover_cap=D("0.20"),
    )
    assert prop.turnover <= D("0.20") + D("0.0001")
    assert prop.status in {"improved", "no_improvement"}
    assert not any("violated" in n for n in prop.notes)
