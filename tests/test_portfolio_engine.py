import json
from pathlib import Path

from backend import portfolio_engine as pe

SEED = json.loads(
    (
        Path(__file__).resolve().parent.parent / "backend/seed/portfolio_v2_seed.json"
    ).read_text()
)


def test_ledger_matches_workbook_totals():
    L = pe.run_ledger(SEED["trades"], SEED["config"]["initial_capital"])
    assert round(L["cash"], 2) == 2517.27
    assert round(L["realized_total"], 2) == 2864.65
    assert len(L["positions"]) == 31
    assert not [r for r in L["rows"] if r["validation"] != "OK"]


def test_oversell_is_invalid_and_not_applied():
    L = pe.run_ledger(
        [
            {
                "id": "a",
                "date": "2026-01-01",
                "ticker": "X",
                "action": "SELL",
                "quantity": 1,
                "fill_price": 5,
            }
        ],
        1000,
    )
    assert (
        L["rows"][0]["validation"] == "INVALID - Insufficient Shares"
        and L["cash"] == 1000
    )


def test_average_cost_realized():
    t = [
        {
            "id": "1",
            "date": "2026-01-01",
            "ticker": "X",
            "action": "BUY",
            "quantity": 10,
            "fill_price": 10,
        },
        {
            "id": "2",
            "date": "2026-01-02",
            "ticker": "X",
            "action": "BUY",
            "quantity": 10,
            "fill_price": 20,
        },
        {
            "id": "3",
            "date": "2026-01-03",
            "ticker": "X",
            "action": "SELL",
            "quantity": 10,
            "fill_price": 30,
        },
    ]
    L = pe.run_ledger(t, 1000)
    assert L["realized_total"] == 150 and L["positions"]["X"] == [10.0, 150.0]


def test_checks_all_pass_with_prices():
    L = pe.run_ledger(SEED["trades"], 100000)
    prices = {k: v[1] / v[0] * 1.05 for k, v in L["positions"].items()}
    h = pe.build_holdings(L, prices, {}, SEED["groups"], {})
    s = pe.summarize(L, h, 100000)
    d = pe.dashboard(h)
    assert all(c["ok"] for c in pe.checks(L, h, s, d, 100000))
