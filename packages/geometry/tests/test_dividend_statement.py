"""The nd_geometry CLI states when q was assumed rather than supplied (issue #32)."""

from nd_geometry.option_combine import dividend_statement


def test_omitted_dividend_keeps_q_zero_and_says_it_is_assumed():
    q, line = dividend_statement(None)
    assert q == 0.0  # numeric output is unchanged from before the flag
    assert "ASSUMED" in line and "not sourced" in line


def test_supplied_dividend_is_used_and_stated_as_supplied():
    q, line = dividend_statement(0.0125)
    assert q == 0.0125
    assert "as supplied" in line and "1.25%" in line
    assert "ASSUMED" not in line
