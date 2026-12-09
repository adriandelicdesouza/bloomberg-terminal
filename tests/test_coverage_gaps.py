"""Regression tests for paths the assessment found untested (#33). Expected values are
worked by hand."""

import json
import math
import shutil
import subprocess

import numpy as np
import pandas as pd
import pytest

from backend import main
from backend import portfolio_api as pa
from backend import portfolio_stats as pst
from backend import signals_engine as se


# ── portfolio_stats.perf_stats ────────────────────────────────────────────────
def test_perf_stats_hand_checked():
    v = [100.0, 110.0, 99.0, 108.9]  # returns +10%, -10%, +10%
    p = pst.perf_stats(v, v, 0.0)
    sd = np.std([0.1, -0.1, 0.1], ddof=1)
    assert p["n"] == 3 and p["total_return"] == pytest.approx(0.089)
    assert p["sharpe"] == pytest.approx((0.1 / 3) / sd * math.sqrt(252))
    assert p["max_drawdown"] == pytest.approx(99 / 110 - 1)
    assert p["win_rate"] == pytest.approx(2 / 3) and p["best_day"] == pytest.approx(0.1)
    assert p["beta"] == pytest.approx(1.0) and p["corr"] == pytest.approx(1.0)
    assert p["alpha_ann"] == pytest.approx(0.0, abs=1e-12)


def test_perf_stats_short_history():
    assert pst.perf_stats([100, 101], None, 0.0)["note"] == "not enough history"


# ── portfolio_stats.risk_decomp ───────────────────────────────────────────────
def test_risk_decomp_two_uncorrelated_equal_vol_assets():
    a = np.tile([0.01, -0.01, 0.01, -0.01], 20)
    b = np.tile([0.01, 0.01, -0.01, -0.01], 20)  # orthogonal to a, same vol
    rets = pd.DataFrame({"A": a, "B": b})
    r = pst.risk_decomp(rets, {"A": 0.5, "B": 0.5})
    assert r["eff_n"] == pytest.approx(2.0)
    assert {x["ticker"]: x["risk_contrib"] for x in r["rows"]} == pytest.approx(
        {"A": 0.5, "B": 0.5}
    )
    assert r["avg_corr"] == pytest.approx(0.0, abs=1e-12)
    assert r["div_ratio"] == pytest.approx(math.sqrt(2))


# ── signals_engine.relative_value and price_signals ───────────────────────────
def test_relative_value_flags_the_cheap_name():
    rng = np.random.default_rng(0)
    rows = []
    for i in range(30):
        g, m, roe, beta = (
            rng.normal(0.1, 0.05),
            rng.normal(0.2, 0.05),
            rng.normal(0.15, 0.05),
            rng.normal(1, 0.2),
        )
        ps = math.exp(1.0 + 4 * g + 3 * m + rng.normal(0, 0.02))
        rows.append(
            {
                "ticker": f"T{i}",
                "ps": ps,
                "pe": None,
                "growth": g,
                "margin": m,
                "roe": roe,
                "beta": beta,
            }
        )
    rows[5]["ps"] /= 3  # trades at a third of its fitted multiple
    out = se.relative_value(rows)
    assert out["diag"]["ps"]["valid"] and out["diag"]["pe"]["valid"] is False
    z = {t: v["ps"]["z"] for t, v in out["by_ticker"].items()}
    assert max(z, key=z.get) == "T5" and z["T5"] > 2


def test_price_signals_on_a_known_path():
    t = np.arange(300)
    c = 100 * np.exp(0.001 * t + 0.0005 * (-1) ** t)
    s = se.price_signals(c, None)
    assert s["mom_12_1"] == pytest.approx(c[-22] / c[-253] - 1)
    assert s["trend_ann"] == pytest.approx(0.252, rel=0.01) and s["trend_t"] > 50
    assert s["rv_ann"] > 0 and "dev_z" in s


def test_price_signals_need_history():
    assert se.price_signals(np.ones(100), None) == {}


# ── options_platform pricing ──────────────────────────────────────────────────
def test_bsm_greeks_hand_checked():
    from options_platform.domain import OptionType
    from options_platform.pricing.bsm import bsm_greeks

    g = bsm_greeks(100, 100, 1, 0.05, 0.20, OptionType.CALL)
    d1 = 0.35
    pdf = math.exp(-d1 * d1 / 2) / math.sqrt(2 * math.pi)
    assert g.delta == pytest.approx(
        0.5 * (1 + math.erf(d1 / math.sqrt(2))), abs=1e-9
    )  # N(0.35) = 0.63683
    assert g.gamma == pytest.approx(pdf / (100 * 0.2), abs=1e-9)  # 0.018762
    assert g.vega == pytest.approx(100 * pdf, abs=1e-9)  # per 1.00 of vol


def test_put_call_parity():
    from options_platform.domain import OptionType
    from options_platform.pricing.bsm import bsm_price

    c = bsm_price(100, 95, 0.5, 0.04, 0.3, OptionType.CALL, 0.01)
    p = bsm_price(100, 95, 0.5, 0.04, 0.3, OptionType.PUT, 0.01)
    assert c - p == pytest.approx(
        100 * math.exp(-0.01 * 0.5) - 95 * math.exp(-0.04 * 0.5), abs=1e-10
    )


def test_crr_converges_to_bsm_and_american_put_premium():
    from options_platform.domain import ExerciseStyle, OptionType
    from options_platform.pricing.binomial import crr_price
    from options_platform.pricing.bsm import bsm_price

    ref = bsm_price(100, 100, 1, 0.05, 0.2, OptionType.CALL)
    assert crr_price(
        100, 100, 1, 0.05, 0.2, OptionType.CALL, ExerciseStyle.EUROPEAN, 0.0, 1001
    ) == pytest.approx(ref, abs=2e-3)
    eu = crr_price(
        100, 110, 1, 0.05, 0.2, OptionType.PUT, ExerciseStyle.EUROPEAN, 0.0, 501
    )
    am = crr_price(
        100, 110, 1, 0.05, 0.2, OptionType.PUT, ExerciseStyle.AMERICAN, 0.0, 501
    )
    assert am > eu


# ── portfolio API history and stats (no network) ──────────────────────────────
@pytest.fixture
def hist_state(monkeypatch):
    state = {
        "trades": [
            {
                "id": "T1",
                "date": "2026-10-01",
                "ticker": "A",
                "action": "BUY",
                "quantity": 10,
                "fill_price": 10.0,
            },
            {
                "id": "T2",
                "date": "2026-10-03",
                "ticker": "A",
                "action": "SELL",
                "quantity": 5,
                "fill_price": 12.0,
            },
        ],
        "config": {"initial_capital": 1000.0, "inception": "2026-10-01"},
        "symbols": {},
        "groups": {},
        "targets": {},
    }
    idx = pd.to_datetime(["2026-10-01", "2026-10-02", "2026-10-03", "2026-10-06"])
    close = pd.DataFrame({"A": [10.0, 11.0, 12.0, 13.0]}, index=idx)
    bench = {"S&P 500": pd.Series([100.0, 101.0, 102.0, 103.0], index=idx)}
    monkeypatch.setattr(pa, "load", lambda: state)
    monkeypatch.setattr(
        pa,
        "market",
        lambda st, tks, start: {
            "close": close,
            "bench": bench,
            "fx": None,
            "fx_series": None,
        },
    )
    monkeypatch.setattr(pa, "info_for", lambda st, tks, fx: {})
    monkeypatch.setattr(pa, "_rf", lambda: 0.0)
    return state


def test_history_values(hist_state):
    h = pa.history()
    # day 1: cash 900 + 10 x 10; day 2: 900 + 110; day 3: sell 5 @ 12 -> cash 960 + 5 x
    # 12; day 4: 960 + 65
    assert h["series"]["Portfolio"] == [1000.0, 1010.0, 1020.0, 1025.0]
    assert h["series"]["S&P 500"] == [1000.0, 1010.0, 1020.0, 1030.0]
    assert (
        h["stats"]["return"] == pytest.approx(0.025) and h["stats"]["max_drawdown"] == 0
    )


def test_stats_endpoint_runs_on_history(hist_state):
    s = pa.stats()
    assert s["perf"]["total_return"] == pytest.approx(0.025) and s["rf"] == 0.0
    assert s["risk"]["note"] == "not enough holdings history"  # one holding


# ── frontend helpers (run with node when it is installed) ─────────────────────
@pytest.mark.skipif(shutil.which("node") is None, reason="node not installed")
def test_frontend_helpers(tmp_path):
    src = open(main.BASE_DIR / "frontend" / "index.html").read()

    def fn(name):
        i = src.index(f"function {name}(")
        depth, j = 0, src.index("{", i)
        while True:
            depth += {"{": 1, "}": -1}.get(src[j], 0)
            j += 1
            if depth == 0:
                return src[i:j]

    js = (
        "\n".join(fn(n) for n in ("fmt", "chgStr", "esc", "safeHref", "currencySymbol"))
        + """
const location = { href: 'https://terminal.example/' };
console.log(JSON.stringify({
  chgNull: chgStr(null), chgUp: chgStr(1.5), esc: esc('<img src=x onerror="a">'),
  hrefJs: safeHref('javascript:alert(1)'),
  hrefOk: safeHref('https://news.example/a?b=1'),
  cad: currencySymbol('CAD'), usd: currencySymbol('USD'),
  none: currencySymbol(null)}));"""
    )
    f = tmp_path / "h.js"
    f.write_text(js)
    out = json.loads(
        subprocess.run(
            ["node", str(f)], capture_output=True, text=True, check=True
        ).stdout
    )
    assert out["chgNull"] == "—" and out["chgUp"].startswith("+1.5")
    assert (
        "<" not in out["esc"]
        and out["hrefJs"] == "#"
        and out["hrefOk"].startswith("https://news.example/")
    )
    assert (out["cad"], out["usd"], out["none"]) == ("C$", "$", "$")
