"""Holdings Total P&L %: unrealized P&L over USD cost basis, from the ledger."""

from app.api.routers.pf_holdings import _total_pnl_pct


def test_gain_is_percent_of_cost_basis():
    out = _total_pnl_pct(
        {
            "unrealized_usd": "500",
            "cost_basis_usd": "2000",
            "mark": {"as_of": "2026-12-08"},
        }
    )
    assert out == {
        "status": "ok",
        "value": "25.00",
        "source": "marks",
        "as_of": "2026-12-08",
    }


def test_loss_is_negative_percent():
    out = _total_pnl_pct(
        {"unrealized_usd": "-100", "cost_basis_usd": "400", "mark": {}}
    )
    assert out["status"] == "ok" and out["value"] == "-25.00"


def test_unpriced_position_stays_unavailable():
    out = _total_pnl_pct(
        {
            "unrealized_usd": {"status": "unavailable", "reason": "x"},
            "cost_basis_usd": "100",
        }
    )
    assert out["status"] == "unavailable"


def test_zero_cost_basis_is_not_a_percent():
    out = _total_pnl_pct({"unrealized_usd": "1", "cost_basis_usd": "0", "mark": {}})
    assert out["status"] == "unavailable"
