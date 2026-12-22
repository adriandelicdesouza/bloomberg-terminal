"""Holdings classification: the classify_holdings job body and the coverage and
subgroup rules. The job's database is replaced by a list, so no Postgres is needed."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest
from platform_data.adapters.yf import Classification
from platform_data.provider import ErrorKind, ProviderError
from platform_data.result import Err, Ok

from app.api.routers import pf_holdings
from app.worker import classify, filings
from app.worker.jobs import TransientError

NOW = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)


class _Source:
    def __init__(self, answers):
        self.answers = answers

    def classification(self, symbol):
        return self.answers[symbol]


def _cls(symbol, sector):
    return Classification(symbol, sector, None, "yfinance", NOW)


@pytest.fixture
def universe(monkeypatch):
    monkeypatch.setattr(
        classify,
        "load_universe",
        lambda conn: [(1, "AAPL"), (2, "SPY"), (3, "ZZZ")],
    )
    written = []
    monkeypatch.setattr(
        classify,
        "upsert_classifications",
        lambda conn, rows: written.extend(rows) or len(rows),
    )
    return written


def test_job_stores_found_profiles_and_counts_gaps(universe):
    source = _Source(
        {
            "AAPL": Ok(_cls("AAPL", "Technology")),
            "SPY": Ok(_cls("SPY", None)),
            "ZZZ": Err(ProviderError("yfinance", ErrorKind.NOT_FOUND, "no profile")),
        }
    )
    counts = classify.run_classify(None, source, {})
    assert counts == {"classified": 2, "not_found": 1}
    assert [iid for iid, _ in universe] == [1, 2]


def test_provider_outage_is_retried_not_written(universe):
    source = _Source(
        {
            "AAPL": Ok(_cls("AAPL", "Technology")),
            "SPY": Err(ProviderError("yfinance", ErrorKind.UNAVAILABLE, "down")),
            "ZZZ": Ok(_cls("ZZZ", "Energy")),
        }
    )
    with pytest.raises(TransientError):
        classify.run_classify(None, source, {})
    assert universe == []


def test_coverage_is_the_asset_class_and_subgroup_is_the_sector():
    assert pf_holdings.coverage_of("equity") == "EQUITY"
    assert pf_holdings.subgroup_of("equity", "Technology") == "Technology"
    assert pf_holdings.subgroup_of("equity", None) == "Unclassified"


def test_non_equities_are_their_own_subgroup_never_a_sector():
    assert pf_holdings.subgroup_of("etf", "Technology") == "ETF"
    assert pf_holdings.subgroup_of("option", None) == "OPTION"
    # cash is its own FX-coverage subgroup (see _KIND_CLASS), never a sector
    assert pf_holdings.subgroup_of("cash", None) == "FX"


class _Sec:
    def __init__(self, answers):
        self.answers = answers

    def submissions_profile(self, cik):
        return self.answers[cik]


def test_sec_pass_stores_sic_and_counts_filers_without_one(monkeypatch):
    monkeypatch.setattr(
        classify,
        "load_sec_universe",
        lambda conn: [(1, "320193"), (2, "999"), (3, "111")],
    )
    stored = []
    monkeypatch.setattr(
        filings,
        "upsert_sec_classification",
        lambda conn, iid, sic, now: stored.append((iid, sic)),
    )
    sec = _Sec(
        {
            "320193": Ok((None, None, "3571")),
            "999": Ok((None, None, None)),
            "111": Err(ProviderError("sec", ErrorKind.NOT_FOUND, "no submissions")),
        }
    )
    counts = classify.sec_sic_pass(None, sec, NOW)
    assert counts == {"sec_classified": 1, "sec_no_sic": 1, "sec_not_found": 1}
    assert stored == [(1, "3571")]


class _Rows:
    def __init__(self, rows):
        self._rows = rows

    def all(self):
        return self._rows


class _LookupSession:
    """Stands in for the session: records SQL and bind params, returns fixed rows."""

    def __init__(self, rows):
        self.rows = rows
        self.calls = []

    def execute(self, stmt, params):
        self.calls.append((str(stmt), params))
        return _Rows(self.rows)


def test_classification_lookup_maps_rows_and_keeps_source_and_as_of():
    when = NOW
    session = _LookupSession(
        [
            (1, "Technology", "Consumer Electronics", "yfinance", when),
            (2, None, None, "sec", None),
        ]
    )
    out = pf_holdings._classifications(session, [1, 2])
    assert out == {
        1: {
            "sector": "Technology",
            "industry": "Consumer Electronics",
            "source": "yfinance",
            "as_of": when.isoformat(),
        },
        2: {"sector": None, "industry": None, "source": "sec", "as_of": None},
    }
    sql, params = session.calls[0]
    assert "ref.instrument_classifications" in sql
    assert "= ANY(:ids)" in sql
    assert params == {"ids": [1, 2]}


def test_classification_lookup_with_no_ids_does_not_query():
    session = _LookupSession([])
    assert pf_holdings._classifications(session, []) == {}
    assert session.calls == []
