"""Postgres store for the HEAT market cache: S&P 500 constituents and quote snapshots.

Rows are the latest good fetch for each key, replaced on refresh. A failed fetch never
reaches the store, so the last good value stays. Each row keeps its source and fetch
time. The API reads these rows at start; the worker job ``market_snapshot_warm`` writes
them.
"""

from __future__ import annotations

import datetime as dt
from collections.abc import Callable, Sequence
from decimal import Decimal

import psycopg
from platform_data.adapters import index_constituents as ic
from platform_data.adapters import price_history as ph
from platform_data.adapters import quote_snapshot as qs

INDEX_SP500 = "sp500"


class PgMarketStore:
    def __init__(self, connect: Callable[[], str]) -> None:
        """``connect`` returns a libpq conninfo string (called per operation)."""
        self._conninfo = connect

    def _connect(self) -> psycopg.Connection:
        return psycopg.connect(self._conninfo())

    def load_constituents(
        self, index_name: str
    ) -> tuple[list[ic.Constituent], dt.datetime] | None:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT symbol, yahoo_symbol, name, sector, source, fetched_at
                FROM market.index_constituent
                WHERE index_name = %s
                ORDER BY symbol
                """,
                (index_name,),
            )
            rows = cur.fetchall()
        if not rows:
            return None
        constituents = [
            ic.Constituent(
                symbol=r[0],
                yahoo_symbol=r[1],
                name=r[2],
                sector=r[3],
                source=r[4],
                fetched_at=r[5],
            )
            for r in rows
        ]
        return constituents, max(r[5] for r in rows)

    def save_constituents(
        self, index_name: str, rows: Sequence[ic.Constituent], fetched_at: dt.datetime
    ) -> None:
        """Replace the stored list for one index in a single transaction."""
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "DELETE FROM market.index_constituent WHERE index_name = %s",
                (index_name,),
            )
            cur.executemany(
                """
                INSERT INTO market.index_constituent
                    (index_name, symbol, yahoo_symbol, name, sector, source, fetched_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                """,
                [
                    (
                        index_name,
                        c.symbol,
                        c.yahoo_symbol,
                        c.name,
                        c.sector,
                        c.source,
                        fetched_at,
                    )
                    for c in rows
                ],
            )

    def load_quotes(self) -> dict[str, qs.QuoteSnapshot]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT symbol, last, previous_close, market_cap, currency, source,
                       fetched_at
                FROM market.quote_snapshot
                """
            )
            rows = cur.fetchall()
        out: dict[str, qs.QuoteSnapshot] = {}
        for r in rows:
            out[r[0]] = qs.QuoteSnapshot(
                symbol=r[0],
                last=_dec_or_none(r[1]),
                previous_close=_dec_or_none(r[2]),
                market_cap=_dec_or_none(r[3]),
                currency=r[4],
                source=r[5],
                fetched_at=r[6],
            )
        return out

    def save_quotes(self, snaps: Sequence[qs.QuoteSnapshot]) -> None:
        """Upsert the latest snapshot per symbol. Unpriced snapshots are skipped."""
        usable = [s for s in snaps if s.last is not None]
        if not usable:
            return
        with self._connect() as conn, conn.cursor() as cur:
            cur.executemany(
                """
                INSERT INTO market.quote_snapshot
                    (symbol, last, previous_close, market_cap, currency, source,
                     fetched_at)
                VALUES (%s, %s, %s, %s, %s, %s, %s)
                ON CONFLICT (symbol) DO UPDATE SET
                    last = EXCLUDED.last,
                    previous_close = EXCLUDED.previous_close,
                    market_cap = EXCLUDED.market_cap,
                    currency = EXCLUDED.currency,
                    source = EXCLUDED.source,
                    fetched_at = EXCLUDED.fetched_at
                """,
                [
                    (
                        s.symbol,
                        s.last,
                        s.previous_close,
                        s.market_cap,
                        s.currency,
                        s.source,
                        s.fetched_at,
                    )
                    for s in usable
                ],
            )

    def load_history(
        self,
    ) -> dict[str, tuple[dt.datetime, list[tuple[dt.date, Decimal]]]]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                """
                SELECT symbol, trade_date, close, fetched_at
                FROM market.price_history_cache
                ORDER BY symbol, trade_date
                """
            )
            rows = cur.fetchall()
        out: dict[str, tuple[dt.datetime, list[tuple[dt.date, Decimal]]]] = {}
        for sym, day, close, fetched_at in rows:
            entry = out.setdefault(sym, (fetched_at, []))
            entry[1].append((day, Decimal(str(close))))
        return out

    def save_history(
        self,
        symbol: str,
        closes: Sequence[tuple[dt.date, Decimal]],
        fetched_at: dt.datetime,
    ) -> None:
        """Replace the stored closes for one symbol in a single transaction."""
        if not closes:
            return
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "DELETE FROM market.price_history_cache WHERE symbol = %s", (symbol,)
            )
            cur.executemany(
                """
                INSERT INTO market.price_history_cache
                    (symbol, trade_date, close, source, fetched_at)
                VALUES (%s, %s, %s, %s, %s)
                """,
                [(symbol, d, c, ph.SOURCE, fetched_at) for d, c in closes],
            )


def _dec_or_none(value: object) -> Decimal | None:
    return None if value is None else Decimal(str(value))
