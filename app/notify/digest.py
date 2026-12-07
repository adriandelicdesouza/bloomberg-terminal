"""Daily digest (#150): Markdown built from stored data only, saved to notify.digests.

Nothing here makes a network call and nothing is sent (outbound stays off). Each input
comes from the caller, who reads the stored tables. A missing input is rendered as
"unavailable" with its reason, never filled in. Every headline carries its source
and URL; a headline without both is refused.
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal, InvalidOperation
from typing import Any

HEADLINE_SOURCES_VERIFIED: tuple[str, ...] = ()  # none verified yet; see the PR


def _money(value: object) -> str | None:
    if value is None:
        return None
    try:
        return f"{Decimal(str(value)).quantize(Decimal('0.01')):,}"
    except (InvalidOperation, ValueError):
        return None


def _unavailable(label: str, reason: str) -> str:
    return f"- {label}: unavailable ({reason})"


def _headline_lines(headlines: Sequence[Mapping[str, Any]] | None) -> list[str]:
    if headlines is None:
        return [_unavailable("Headlines", "no verified headline source")]
    if not headlines:
        return ["- No headlines in the stored data for this day."]
    lines = []
    for h in headlines:
        source, url, title = h.get("source"), h.get("url"), h.get("title")
        if not (source and url and title):
            raise ValueError("headline needs title, source and url")
        lines.append(f"- {title} ({source}) {url}")
    return lines


def render_digest(
    digest_date: date,
    *,
    nav: object = None,
    nav_as_of: date | None = None,
    pnl: object = None,
    pnl_currency: str = "USD",
    events: Sequence[Mapping[str, Any]] | None = None,
    filings: Sequence[Mapping[str, Any]] | None = None,
    headlines: Sequence[Mapping[str, Any]] | None = None,
) -> str:
    """Render the digest Markdown. Pass ``None`` for any input that is not stored."""
    out = [f"# Daily digest {digest_date.isoformat()}", ""]

    out.append("## NAV")
    nav_text = _money(nav)
    if nav_text is None:
        out.append(_unavailable("NAV", "no stored NAV for this date"))
    else:
        as_of = nav_as_of.isoformat() if nav_as_of else "unknown date"
        out.append(f"- NAV: {nav_text} (as of {as_of})")
    out.append("")

    out.append("## P&L")
    pnl_text = _money(pnl)
    if pnl_text is None:
        out.append(_unavailable("P&L", "no stored P&L for this date"))
    else:
        out.append(f"- P&L: {pnl_text} {pnl_currency}")
    out.append("")

    out.append("## Events")
    if events is None:
        out.append(_unavailable("Events", "not read"))
    elif not events:
        out.append("- No rule events today.")
    else:
        for e in events:
            out.append(f"- [{e.get('severity', 'info')}] {e.get('text', '')}")
    out.append("")

    out.append("## Filings")
    if filings is None:
        out.append(_unavailable("Filings", "not read"))
    elif not filings:
        out.append("- No new filings in the stored data.")
    else:
        for f in filings:
            if not (f.get("source") and f.get("url")):
                raise ValueError("filing needs source and url")
            form, title = f.get("form", "filing"), f.get("title", "")
            out.append(f"- {form} {title} ({f['source']}) {f['url']}")
    out.append("")

    out.append("## Headlines")
    out.extend(_headline_lines(headlines))
    out.append("")
    return "\n".join(out)


def store_digest(
    conn: Any,
    digest_date: date,
    body: str,
    headlines: Sequence[Mapping[str, Any]] | None = None,
) -> int:
    """Insert one digest row into notify.digests and return its id. Sends nothing."""
    with conn.cursor() as cur:
        cur.execute(
            "INSERT INTO notify.digests (digest_date, body, headlines) "
            "VALUES (%s, %s, %s::jsonb) RETURNING id",
            (digest_date, body, json.dumps(list(headlines or []), default=str)),
        )
        return int(cur.fetchone()[0])
