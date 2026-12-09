"""Shared valuation defaults (#5, #12, #17): one set of numbers, checked against the
geometry package."""

import re

import pytest

from backend import valuation_defaults as vd


def _flat(path):
    """Source text with all whitespace removed, so formatting does not matter."""
    return re.sub(r"\s+", "", open(path).read())


def test_geometry_package_uses_the_shared_defaults():
    from nd_geometry import dcf as nd_dcf
    from nd_geometry import filings

    src = _flat(filings.__file__)
    assert f'DriverSpec("terminal_growth",0.01,{vd.TERMINAL_GROWTH / 100},0.03' in src
    assert f'add("tax_rate",tax_rate,(0.20,{vd.DEFAULT_TAX_RATE / 100},0.30)' in src
    erp_lo, erp_hi, erp_base = nd_dcf.ERP_RANGE
    assert (erp_lo, erp_hi, erp_base) == (0.0375, 0.055, vd.ERP / 100)


def test_engine_market_inputs_use_shared_spread_and_beta(monkeypatch):
    from backend import engine_api

    assert engine_api.DEBT_SPREAD == vd.DEBT_SPREAD / 100
    assert engine_api.vd.blume_beta is vd.blume_beta


@pytest.mark.parametrize(
    "raw,expected",
    [
        (1.0, 1.0),
        (1.5, 0.67 * 1.5 + 0.33),
        (3.5, 2.0),
        (0.1, 0.5),
        (None, 1.0),
        (-0.2, 1.0),
        ("x", 1.0),
    ],
)
def test_blume_beta(raw, expected):
    assert vd.blume_beta(raw)[0] == pytest.approx(expected)


def test_risk_free_prefers_fred_then_tnx_then_fallback():
    vd._RF_CACHE.clear()
    assert vd.risk_free_rate(fred=lambda: 4.1, tnx=lambda: 9.9)[0] == 4.1
    vd._RF_CACHE.clear()
    rate, src = vd.risk_free_rate(fred=lambda: None, tnx=lambda: 4.3)
    assert rate == 4.3 and "TNX" in src
    vd._RF_CACHE.clear()

    def boom():
        raise OSError("down")

    rate, src = vd.risk_free_rate(fred=boom, tnx=boom)
    assert rate == vd.RISK_FREE_FALLBACK and "assumed" in src
    vd._RF_CACHE.clear()


# ── #5 tax normalisation ──────────────────────────────────────────────────────
def test_tax_positive_income_uses_median_of_recent_years():
    years = [(str(2016 + i), 20 + i, 100) for i in range(8)]  # 20%..27%
    r = vd.normalized_tax_rate(years)
    assert r["rate"] == pytest.approx(25.0)  # median of 23..27
    assert (
        r["used_years"] == ["2019", "2020", "2021", "2022", "2023"]
        and r["excluded"] == []
    )


def test_tax_loss_years_and_benefits_are_excluded():
    years = [
        ("2019", 21, 100),
        ("2020", -30, -200),
        ("2021", -15, 100),
        ("2022", 22, 100),
        ("2023", 23, 100),
    ]
    r = vd.normalized_tax_rate(years)
    reasons = {e["year"]: e["reason"] for e in r["excluded"]}
    assert reasons == {"2020": "pretax loss", "2021": "tax benefit (negative rate)"}
    assert r["rate"] == pytest.approx(22.0)


def test_tax_zero_pretax_and_one_off_spike():
    years = [
        ("2020", 5, 0),
        ("2021", 90, 100),
        ("2022", 20, 100),
        ("2023", 24, 100),
        ("2024", 22, 100),
    ]
    r = vd.normalized_tax_rate(years)
    reasons = {e["year"]: e["reason"] for e in r["excluded"]}
    assert reasons["2020"] == "zero pretax income" and "one-off" in reasons["2021"]
    assert r["rate"] == pytest.approx(22.0)


def test_tax_missing_data_falls_back_to_default():
    r = vd.normalized_tax_rate([("2022", None, 100), ("2023", 10, None)])
    assert r["rate"] == vd.DEFAULT_TAX_RATE and r["method"] == "default"


def test_tax_thin_history_blends_toward_default():
    r = vd.normalized_tax_rate([("2023", 10, 100)])  # one usable year at 10%
    assert r["rate"] == pytest.approx(10 / 3 + vd.DEFAULT_TAX_RATE * 2 / 3)


def test_tax_rate_is_held_inside_clip():
    r = vd.normalized_tax_rate([(str(2019 + i), 48, 100) for i in range(5)])
    assert r["rate"] == vd.TAX_RATE_CLIP[1]
