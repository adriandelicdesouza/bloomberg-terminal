"""Digest (#150): renders from fixtures with no network; unavailable inputs stay unavailable."""

import os
import socket
from datetime import date

import pytest

from app.notify.digest import render_digest

DB_URL = os.environ.get("PF_TEST_DATABASE_URL")
D = date(2026, 12, 7)


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def boom(*a, **k):
        raise AssertionError("digest made a network call")

    monkeypatch.setattr(socket, "create_connection", boom)
    monkeypatch.setattr(socket.socket, "connect", boom)


def test_full_fixture_renders_exactly():
    md = render_digest(
        D,
        nav="1234567.5",
        nav_as_of=date(2026, 12, 4),
        pnl="-250.1",
        events=[{"severity": "warning", "text": "AAPL above 300"}],
        filings=[
            {
                "form": "10-Q",
                "title": "Q3",
                "source": "SEC EDGAR",
                "url": "https://sec.example/q3",
            }
        ],
        headlines=[
            {
                "title": "Rates steady",
                "source": "Example Wire",
                "url": "https://news.example/a",
            }
        ],
    )
    assert md == (
        "# Daily digest 2026-12-07\n\n"
        "## NAV\n- NAV: 1,234,567.50 (as of 2026-12-04)\n\n"
        "## P&L\n- P&L: -250.10 USD\n\n"
        "## Events\n- [warning] AAPL above 300\n\n"
        "## Filings\n- 10-Q Q3 (SEC EDGAR) https://sec.example/q3\n\n"
        "## Headlines\n- Rates steady (Example Wire) https://news.example/a\n"
    )


def test_missing_inputs_are_unavailable_not_zero():
    md = render_digest(D)
    assert "- NAV: unavailable (no stored NAV for this date)" in md
    assert "- P&L: unavailable (no stored P&L for this date)" in md
    assert "- Headlines: unavailable (no verified headline source)" in md
    assert "0.00" not in md


def test_empty_lists_say_none_not_unavailable():
    md = render_digest(D, events=[], filings=[], headlines=[])
    assert "No rule events today." in md
    assert "No new filings" in md
    assert "No headlines in the stored data" in md


def test_headline_without_url_is_refused():
    with pytest.raises(ValueError):
        render_digest(D, headlines=[{"title": "x", "source": "y"}])


def test_filing_without_url_is_refused():
    with pytest.raises(ValueError):
        render_digest(D, filings=[{"form": "8-K", "title": "x", "source": "SEC"}])


def test_bad_decimal_shows_unavailable():
    assert "NAV: unavailable" in render_digest(D, nav="not-a-number")


@pytest.mark.skipif(not DB_URL, reason="set PF_TEST_DATABASE_URL (migrated to head)")
def test_digest_row_stored_in_postgres():
    import json

    import psycopg

    from app.notify.digest import store_digest

    conn = psycopg.connect(DB_URL.replace("postgresql+psycopg://", "postgresql://"))
    try:
        body = render_digest(D)
        new_id = store_digest(conn, date(2099, 1, 1), body)
        row = conn.execute(
            "SELECT body, headlines FROM notify.digests WHERE id = %s", (new_id,)
        ).fetchone()
        assert row[0] == body
        assert json.loads(json.dumps(row[1])) == []
    finally:
        conn.rollback()
        conn.close()
