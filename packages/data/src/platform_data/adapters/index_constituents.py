"""Index constituents, general layer (HEAT and later features).

Source: the MediaWiki API parse of "List of S&P 500 companies" on English Wikipedia
(``action=parse``). Wikipedia text is CC BY-SA 4.0 and must be attributed. The API is
used
rather than scraping the rendered page, with a descriptive User-Agent that carries no
contact
details.

Terms: ``TERMS_CHECKED`` records the check of the Wikimedia API access policy
(2026-12-11).
Adrian to confirm before any redistribution.

Every constituent keeps ``source``, the page title and the fetch time. A failed fetch
raises
``ConstituentsError``; nothing is invented, and callers show the index as unavailable.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from html.parser import HTMLParser

import httpx

TERMS_CHECKED = "2026-12-11"
SOURCE = "wikipedia:List_of_S&P_500_companies"
API_URL = "https://en.wikipedia.org/w/api.php"
PAGE = "List of S&P 500 companies"
USER_AGENT = "finance-platform-index-constituents/0.1"
MIN_ROWS = 450  # the index has about 500 members; fewer means the table changed shape.
_FOOTNOTE = re.compile(r"\[[^\]]*\]")


class ConstituentsError(RuntimeError):
    """The constituent list could not be fetched or parsed."""


@dataclass(frozen=True)
class Constituent:
    symbol: str  # as the index lists it, e.g. BRK.B
    yahoo_symbol: str  # the form quote sources expect, e.g. BRK-B
    name: str
    sector: str | None
    source: str
    fetched_at: dt.datetime


class _ConstituentTableParser(HTMLParser):
    """Collects the cell text of rows in the table with id ``constituents``."""

    def __init__(self) -> None:
        super().__init__()
        self.rows: list[list[str]] = []
        self._in_table = False
        self._depth = 0
        self._done = False
        self._row: list[str] | None = None
        self._cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs) -> None:
        if self._done:
            return
        if (
            tag == "table"
            and not self._in_table
            and dict(attrs).get("id") == "constituents"
        ):
            self._in_table, self._depth = True, 1
        elif not self._in_table:
            return
        elif tag == "table":
            self._depth += 1
        elif tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []

    def handle_endtag(self, tag: str) -> None:
        if not self._in_table:
            return
        if tag == "table":
            self._depth -= 1
            if self._depth == 0:
                self._in_table, self._done = False, True
        elif tag in ("td", "th") and self._cell is not None and self._row is not None:
            self._row.append(" ".join("".join(self._cell).split()))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            if self._row:
                self.rows.append(self._row)
            self._row = None

    def handle_data(self, data: str) -> None:
        if self._cell is not None:
            self._cell.append(data)


def parse_constituents(html: str, fetched_at: dt.datetime) -> list[Constituent]:
    """Parse the constituents table HTML. Raises ``ConstituentsError`` on an unexpected
    shape."""
    parser = _ConstituentTableParser()
    parser.feed(html)
    out: list[Constituent] = []
    for row in parser.rows:
        if len(row) < 3 or row[0] in ("", "Symbol"):
            continue
        symbol = row[0]
        out.append(
            Constituent(
                symbol=symbol,
                yahoo_symbol=symbol.replace(".", "-"),
                name=_FOOTNOTE.sub("", row[1]).strip(),
                sector=row[2] or None,
                source=SOURCE,
                fetched_at=fetched_at,
            )
        )
    if len(out) < MIN_ROWS:
        raise ConstituentsError(
            f"constituents table has {len(out)} rows, expected about 500"
        )
    return out


def fetch_constituents(client: httpx.Client | None = None) -> list[Constituent]:
    """Fetch and parse the current list through the MediaWiki API."""
    params = {
        "action": "parse",
        "page": PAGE,
        "prop": "text",
        "format": "json",
        "formatversion": "2",
    }
    now = dt.datetime.now(dt.UTC)
    try:
        if client is None:
            with httpx.Client(timeout=20, headers={"User-Agent": USER_AGENT}) as c:
                resp = c.get(API_URL, params=params)
        else:
            resp = client.get(API_URL, params=params)
        resp.raise_for_status()
        html = resp.json()["parse"]["text"]
    except (httpx.HTTPError, KeyError, ValueError) as exc:
        raise ConstituentsError(f"fetch failed: {type(exc).__name__}") from exc
    return parse_constituents(html, now)
