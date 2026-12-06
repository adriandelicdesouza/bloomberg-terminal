"""Implied share price over a grid of WACC and terminal growth values."""

from dcf_core.valuation import calculate_dcf


def sensitivity_grid(
    ufcfs: list[float],
    waccs: list[float],
    terminal_growths: list[float],
    debt: float,
    cash: float,
    shares_outstanding: float,
    mid_year: bool = False,
) -> list[list[float | None]]:
    """Rows follow ``waccs`` and columns follow ``terminal_growths``.

    A cell is None where the Gordon growth terminal value is undefined (WACC <= growth).
    """
    grid: list[list[float | None]] = []
    for w in waccs:
        row: list[float | None] = []
        for g in terminal_growths:
            if w <= g:
                row.append(None)
                continue
            row.append(
                calculate_dcf(ufcfs, w, g, debt, cash, shares_outstanding, mid_year=mid_year)[
                    "implied_share_price"
                ]
            )
        grid.append(row)
    return grid


def format_grid(
    grid: list[list[float | None]], waccs: list[float], terminal_growths: list[float]
) -> str:
    header = "WACC \\ g  " + "".join(f"{g:>10.2%}" for g in terminal_growths)
    lines = [header]
    for w, row in zip(waccs, grid, strict=True):
        cells = "".join(f"{'n/a':>10}" if v is None else f"{v:>10.2f}" for v in row)
        lines.append(f"{w:>9.2%} " + cells)
    return "\n".join(lines)
