"""Weighted average cost of capital from a CAPM cost of equity and an after-tax cost of debt."""


def cost_of_equity(risk_free_rate: float, beta: float, equity_risk_premium: float) -> float:
    """CAPM: r_e = r_f + beta * ERP."""
    return risk_free_rate + beta * equity_risk_premium


def after_tax_cost_of_debt(pre_tax_cost_of_debt: float, tax_rate: float) -> float:
    return pre_tax_cost_of_debt * (1 - tax_rate)


def wacc(
    equity_value: float,
    debt_value: float,
    cost_of_equity: float,
    pre_tax_cost_of_debt: float,
    tax_rate: float,
) -> float:
    """Market-value weights. Raises if both values are zero or either is negative."""
    if equity_value < 0 or debt_value < 0:
        raise ValueError("Equity and debt values must not be negative.")
    total = equity_value + debt_value
    if total == 0:
        raise ValueError("Equity plus debt must be greater than zero.")
    return (
        equity_value / total * cost_of_equity
        + debt_value / total * after_tax_cost_of_debt(pre_tax_cost_of_debt, tax_rate)
    )


def wacc_build_up(
    risk_free_rate: float,
    beta: float,
    equity_risk_premium: float,
    pre_tax_cost_of_debt: float,
    tax_rate: float,
    equity_value: float,
    debt_value: float,
) -> dict:
    """Every step of the build-up, so the result can be shown and audited."""
    re = cost_of_equity(risk_free_rate, beta, equity_risk_premium)
    rd = after_tax_cost_of_debt(pre_tax_cost_of_debt, tax_rate)
    total = equity_value + debt_value
    return {
        "cost_of_equity": re,
        "after_tax_cost_of_debt": rd,
        "equity_weight": equity_value / total if total else float("nan"),
        "debt_weight": debt_value / total if total else float("nan"),
        "wacc": wacc(equity_value, debt_value, re, pre_tax_cost_of_debt, tax_rate),
    }
