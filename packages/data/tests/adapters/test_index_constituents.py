"""Index constituents and quote snapshots, with no network: fixtures and fake backends
only."""

from __future__ import annotations

import datetime as dt
from decimal import Decimal

import httpx
import pytest
from platform_data.adapters import index_constituents as ic
from platform_data.adapters import quote_snapshot as qs

NOW = dt.datetime(2026, 12, 11, tzinfo=dt.UTC)


def _table(n: int, extra: str = "") -> str:
    rows = ["<tr><th>Symbol</th><th>Security</th><th>GICS Sector</th></tr>"]
    for i in range(n):
        sym = "BRK.B" if i == 0 else f"T{i:03d}"
        rows.append(
            f'<tr><td><a href="x">{sym}</a></td><td>Co {i}<sup>[{i}]</sup></td>'
            f"<td>Information Technology</td></tr>"
        )
    return f'<table id="constituents"><tbody>{"".join(rows)}</tbody></table>{extra}'


def test_parse_reads_symbol_name_sector_and_strips_footnotes() -> None:
    html = f"<p>intro</p>{
        _table(MIN := ic.MIN_ROWS)
    }<table><tr><td>other</td></tr></table>"
    rows = ic.parse_constituents(html, NOW)
    assert len(rows) == MIN
    first = rows[0]
    assert first.symbol == "BRK.B"
    assert first.yahoo_symbol == "BRK-B"
    assert first.name == "Co 0"
    assert first.sector == "Information Technology"
    assert first.source == ic.SOURCE
    assert first.fetched_at == NOW


def test_parse_rejects_a_table_with_too_few_rows() -> None:
    with pytest.raises(ic.ConstituentsError, match="rows"):
        ic.parse_constituents(_table(10), NOW)


def test_parse_rejects_a_page_without_the_table() -> None:
    with pytest.raises(ic.ConstituentsError):
        ic.parse_constituents("<p>no table here</p>", NOW)


def test_fetch_uses_the_api_and_maps_http_errors() -> None:
    body = {"parse": {"text": _table(ic.MIN_ROWS)}}

    def ok(request: httpx.Request) -> httpx.Response:
        assert request.url.params["action"] == "parse"
        assert request.url.params["page"] == ic.PAGE
        return httpx.Response(200, json=body)

    client = httpx.Client(transport=httpx.MockTransport(ok))
    assert len(ic.fetch_constituents(client)) == ic.MIN_ROWS

    bad = httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(503)))
    with pytest.raises(ic.ConstituentsError, match="fetch failed"):
        ic.fetch_constituents(bad)


def test_snapshot_keeps_positive_values_and_drops_bad_ones() -> None:
    snap = qs.snapshot(
        "AAPL",
        {
            "last_price": 190.5,
            "previous_close": 0,
            "market_cap": "3e12",
            "currency": "usd",
        },
        NOW,
    )
    assert snap.last == Decimal("190.5")
    assert snap.previous_close is None  # zero is unavailable, not a price
    assert snap.market_cap == Decimal("3E+12")
    assert snap.currency == "USD"
    assert snap.source == qs.SOURCE


def test_snapshot_with_no_fields_is_all_none() -> None:
    snap = qs.snapshot("XYZ", None, NOW)
    assert snap.last is None and snap.market_cap is None and snap.currency is None
