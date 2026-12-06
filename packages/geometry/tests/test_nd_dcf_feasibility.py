"""WACC versus terminal-growth feasibility is checked before sampling (issue #10)."""

import pytest
from nd_fixtures import company_stub

from nd_geometry.dcf import built_wacc_range, company_model


def test_built_wacc_range_matches_hand_computed_extremes():
    low, high = built_wacc_range(company_stub())
    # ERP range is ERP_RANGE = (0.0375, 0.055, 0.0425) (low, high, base), ported from the terminal's
    # vendored copy; OPM used 0.04 / 0.07. Expectations below use the ported range.
    # Lowest: debt weight 0.30, rf 0.03, beta 0.8, erp 0.0375, kd 0.04, tax 0.30.
    expected_low = 0.7 * (0.03 + 0.8 * 0.0375) + 0.3 * 0.04 * (1 - 0.30)
    # Highest: debt weight 0.05, rf 0.055, beta 1.3, erp 0.055, kd 0.07, tax 0.20.
    expected_high = 0.95 * (0.055 + 1.3 * 0.055) + 0.05 * 0.07 * (1 - 0.20)
    assert low == pytest.approx(expected_low)
    assert high == pytest.approx(expected_high)


def test_seven_percent_growth_override_fails_before_sampling_and_names_drivers():
    # Issue #10: terminal growth up to 7% with wacc_build can meet a built WACC near 5%.
    company = company_stub(tg=(0.01, 0.02, 0.07))
    with pytest.raises(ValueError) as exc:
        company_model(company, wacc_build=True)
    message = str(exc.value)
    assert "terminal_growth" in message
    assert "equity_beta" in message and "debt_weight" in message


def test_feasible_built_wacc_builds_model():
    model, _ = company_model(company_stub(), wacc_build=True)
    assert "rf" in model.input_names and "wacc" not in model.input_names


def test_top_down_wacc_guard_still_fires():
    with pytest.raises(ValueError, match="wacc"):
        company_model(company_stub(tg=(0.01, 0.09, 0.09)), wacc_build=False)


def test_top_down_boundary_wacc_equal_to_growth_is_rejected():
    # WACC may not equal terminal growth: at wacc.low == tg.high some draw would divide by zero.
    with pytest.raises(ValueError, match="terminal_growth"):
        company_model(
            company_stub(tg=(0.01, 0.02, 0.08), wacc=(0.08, 0.10, 0.12)), wacc_build=False
        )
    model, _ = company_model(
        company_stub(tg=(0.01, 0.02, 0.0799), wacc=(0.08, 0.10, 0.12)), wacc_build=False
    )
    assert "wacc" in model.input_names


def test_built_wacc_boundary_is_exact():
    low, _ = built_wacc_range(company_stub())
    with pytest.raises(ValueError, match="built WACC"):
        company_model(company_stub(tg=(0.01, 0.02, low)), wacc_build=True)
    model, _ = company_model(company_stub(tg=(0.01, 0.02, low - 1e-6)), wacc_build=True)
    assert "rf" in model.input_names


def test_infeasible_config_is_rejected_before_any_sampling(monkeypatch):
    # The whole analysis entry point must fail before a single belief draw is made.
    import nd_geometry.company as company_module

    def no_sampling(*args, **kwargs):
        raise AssertionError("belief_density ran before the feasibility check")

    monkeypatch.setattr(
        company_module,
        "company_from_facts",
        lambda raw, **kwargs: company_stub(tg=(0.01, 0.02, 0.09)),
    )
    monkeypatch.setattr(company_module, "belief_density", no_sampling)
    with pytest.raises(ValueError, match="terminal_growth"):
        company_module.analyse_company(
            "TEST", raw={}, market_price=10.0, backtest=False, correlation="none"
        )
