import datetime as dt

from fxdata.cli import market_open


def utc(s: str) -> dt.datetime:
    return dt.datetime.fromisoformat(s).replace(tzinfo=dt.timezone.utc)


def test_market_hours_follow_new_york_17h_rollover():
    # Oct 2026 is EDT (UTC-4): Sunday 17:00 NY is 21:00 UTC, Friday 17:00 NY is 21:00 UTC
    assert not market_open(utc("2026-10-04T20:59"))  # Sun 16:59 NY
    assert market_open(utc("2026-10-04T21:00"))      # Sun 17:00 NY opens
    assert market_open(utc("2026-10-09T20:59"))      # Fri 16:59 NY still open
    assert not market_open(utc("2026-10-09T21:00"))  # Fri 17:00 NY closes
    assert not market_open(utc("2026-10-10T12:00"))  # Saturday
    assert market_open(utc("2026-10-07T12:00"))      # Wednesday


def test_market_hours_across_dst_change():
    # US DST ends Sun 2026-11-01 (EDT UTC-4 -> EST UTC-5). Friday 17:00 NY moves from 21:00 to 22:00 UTC.
    assert market_open(utc("2026-10-30T20:59"))      # Fri 16:59 EDT, open
    assert not market_open(utc("2026-10-30T21:00"))  # Fri 17:00 EDT, closed
    assert market_open(utc("2026-11-06T21:59"))      # Fri 16:59 EST, open
    assert not market_open(utc("2026-11-06T22:00"))  # Fri 17:00 EST, closed
