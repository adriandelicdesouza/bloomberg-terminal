from dcf_core.forecast import forecast_ufcf
from dcf_core.sensitivity import format_grid, sensitivity_grid
from dcf_core.valuation import calculate_dcf
from dcf_core.wacc import wacc_build_up


def ask_yes(prompt: str) -> bool:
    return input(f"{prompt} [y/N]: ").strip().lower() == "y"

def main() -> None:
    print("DCF Valuation")
    print("=============")

    historical_revenues = []

    print("\nHistorical Revenue")
    print("==================")

    for year in range(1, 6):
        revenue = float(
            input(f"Historical Year {year} revenue ($M): ")
        )
        historical_revenues.append(revenue)

    print("\nHistorical Revenue")
    print("==================")

    for year, revenue in enumerate(historical_revenues, start=1):
        print(f"Year {year}: ${revenue:.2f}M")

    growth_rates = []
    ebit_margins = []
    tax_rates = []
    d_and_a_percents = []
    capex_percents = []
    nwc_percents = []

    for year in range(1, 6):
        print(f"\nYear {year}")
        print("-------")

        growth_rates.append(
            float(input("Revenue growth (%): ")) / 100
        )

        ebit_margins.append(
            float(input("EBIT margin (%): ")) / 100
        )

        tax_rates.append(
            float(input("Tax rate (%): ")) / 100
        )

        d_and_a_percents.append(
            float(input("D&A as % of revenue (%): ")) / 100
        )

        capex_percents.append(
            float(input("CapEx as % of revenue (%): ")) / 100
        )

        nwc_percents.append(
            float(input("Net working capital as % of revenue (%): ")) / 100
        )

    ufcfs = forecast_ufcf(
        starting_revenue=historical_revenues[-1],
        growth_rates=growth_rates,
        ebit_margins=ebit_margins,
        tax_rates=tax_rates,
        d_and_a_percents=d_and_a_percents,
        capex_percents=capex_percents,
        nwc_percents=nwc_percents,
    )

    print("\nForecast UFCF")
    print("=============")

    for year, ufcf in enumerate(ufcfs, start=1):
        print(f"Year {year}: ${ufcf:.2f}M")

    if ask_yes("Build WACC from CAPM inputs?"):
        build = wacc_build_up(
            risk_free_rate=float(input("Risk-free rate (%): ")) / 100,
            beta=float(input("Equity beta: ")),
            equity_risk_premium=float(input("Equity risk premium (%): ")) / 100,
            pre_tax_cost_of_debt=float(input("Pre-tax cost of debt (%): ")) / 100,
            tax_rate=float(input("Marginal tax rate (%): ")) / 100,
            equity_value=float(input("Market value of equity ($M): ")),
            debt_value=float(input("Market value of debt ($M): ")),
        )
        print(f"Cost of equity: {build['cost_of_equity']:.2%}")
        print(f"After-tax cost of debt: {build['after_tax_cost_of_debt']:.2%}")
        print(f"Weights: equity {build['equity_weight']:.1%}, debt {build['debt_weight']:.1%}")
        wacc = build["wacc"]
    else:
        wacc = float(input("WACC (%): ")) / 100

    print(f"WACC: {wacc:.2%}")

    mid_year = ask_yes("Use the mid-year discounting convention?")

    terminal_growth = float(input("Terminal growth (%): ")) / 100

    print(f"Terminal growth: {terminal_growth}")

    debt = float(input("Debt ($M): "))
    print(f"Debt: ${debt:.2f}M")

    cash = float(input("Cash ($M): "))
    print(f"Cash: ${cash:.2f}M")

    shares_outstanding = float(input("Shares outstanding (M): "))
    print(f"Shares outstanding: {shares_outstanding:.2f}M")

    result = calculate_dcf(
        ufcfs=ufcfs,
        wacc=wacc,
        terminal_growth=terminal_growth,
        debt=debt,
        cash=cash,
        shares_outstanding=shares_outstanding,
        mid_year=mid_year,
    )

    print("\nDCF Valuation")
    print("=============")

    print(f"PV of UFCF: ${result['present_value_of_ufcf']:.2f}M")
    print(f"Terminal Value: ${result['terminal_value']:.2f}M")
    print(f"PV of Terminal Value: ${result['present_value_of_terminal_value']:.2f}M")
    print(f"Enterprise Value: ${result['enterprise_value']:.2f}M")
    print(f"Equity Value: ${result['equity_value']:.2f}M")
    print(f"Implied Share Price: ${result['implied_share_price']:.2f}")

    if ask_yes("\nShow a WACC x terminal growth sensitivity table?"):
        waccs = [wacc + step for step in (-0.02, -0.01, 0.0, 0.01, 0.02)]
        growths = [terminal_growth + step for step in (-0.01, -0.005, 0.0, 0.005, 0.01)]
        grid = sensitivity_grid(
            ufcfs, waccs, growths, debt, cash, shares_outstanding, mid_year=mid_year
        )
        print("\nImplied share price")
        print(format_grid(grid, waccs, growths))

if __name__ == "__main__":
    main()