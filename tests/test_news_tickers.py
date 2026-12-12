"""News headline tagging and query matching (#601)."""

from app.api.routers.news import matches_query, tag_tickers


def test_sp_is_not_tagged_as_the_symbol_s() -> None:
    assert tag_tickers("S&P 500 closes higher", {"S", "SPY"}) == []


def test_symbol_as_a_whole_word_is_still_tagged() -> None:
    assert tag_tickers("SentinelOne (S) shares rise", {"S"}) == ["S"]
    assert tag_tickers("AAPL beats estimates", {"AAPL", "MSFT"}) == ["AAPL"]


def test_query_filters_general_headlines_by_whole_word() -> None:
    assert matches_query("Apple unveils new chip", ["AAPL", "Apple"])
    assert not matches_query("Bank of America earnings", ["AAPL"])
    assert not matches_query("Pineapple prices rise", ["Apple"])


def test_single_letter_query_words_do_not_match() -> None:
    assert not matches_query("S&P 500 rallies", ["S"])
