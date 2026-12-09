"""SIC code to industry division (the SEC's major groups). Pure, no I/O.

The SEC gives every filer a Standard Industrial Classification code in its submissions.
The first two digits name a major group; this maps those groups to plain division names.
"""

from __future__ import annotations

# (first major group, last major group, division name), inclusive ranges.
_DIVISIONS: tuple[tuple[int, int, str], ...] = (
    (1, 9, "Agriculture, forestry and fishing"),
    (10, 14, "Mining"),
    (15, 17, "Construction"),
    (20, 39, "Manufacturing"),
    (40, 49, "Transportation, communications, utilities"),
    (50, 51, "Wholesale trade"),
    (52, 59, "Retail trade"),
    (60, 67, "Finance, insurance and real estate"),
    (70, 89, "Services"),
    (91, 99, "Public administration"),
)


def sic_division(sic: str | None) -> str | None:
    """The division for a SIC code such as "3571"; None when there is no usable code."""
    if not sic or not sic.strip().isdigit():
        return None
    group = int(sic.strip()[:2])
    for low, high, name in _DIVISIONS:
        if low <= group <= high:
            return name
    return None
