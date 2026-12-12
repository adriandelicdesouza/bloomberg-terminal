"""Headline tagging: "S&P" is not the symbol S (#601)."""

from app.api.routers.news import tag_tickers


def test_sp_is_not_tagged_as_the_symbol_s() -> None:
    assert tag_tickers("S&P 500 closes higher", {"S", "SPY"}) == []


def test_symbol_as_a_whole_word_is_still_tagged() -> None:
    assert tag_tickers("SentinelOne (S) shares rise", {"S"}) == ["S"]
    assert tag_tickers("AAPL beats estimates", {"AAPL", "MSFT"}) == ["AAPL"]
