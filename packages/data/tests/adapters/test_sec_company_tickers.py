"""SEC company_tickers.json parsing: ticker to zero-padded CIK."""

from platform_data.adapters.sec import parse_company_tickers

SAMPLE = b"""{
  "0": {"cik_str": 320193, "ticker": "aapl", "title": "Apple Inc."},
  "1": {"cik_str": 1800, "ticker": "ABT", "title": "Abbott"},
  "2": {"cik_str": 1800, "ticker": "ABT2", "title": "Duplicate CIK"},
  "3": {"cik_str": 0, "ticker": "BAD", "title": "Zero CIK"},
  "4": {"cik_str": 12.5, "ticker": "FRAC", "title": "Fractional CIK"},
  "5": {"cik_str": 999, "ticker": "", "title": "No ticker"}
}"""


def test_maps_upper_case_ticker_to_padded_cik() -> None:
    out = parse_company_tickers(SAMPLE)
    assert out["AAPL"] == "0000320193"
    assert out["ABT"] == "0000001800"
    assert out["ABT2"] == "0000001800"


def test_skips_rows_without_a_valid_cik_or_ticker() -> None:
    out = parse_company_tickers(SAMPLE)
    assert "BAD" not in out
    assert "FRAC" not in out
    assert "" not in out


def test_rejects_non_object_payload() -> None:
    import pytest
    from platform_data.provider import ProviderError

    with pytest.raises(ProviderError):
        parse_company_tickers(b"[]")
