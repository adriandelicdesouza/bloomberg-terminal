"""Reproducible GIS relevance probe for issue #111 (D7b research).

Read-only. Calls only the geospatial-intelligence service through packages/geo
(GeoClient). Prints capability results; prints holdings tickers only, never values.

Usage (from the repo root, with the shared venv):
    GEO_BASE_URL=http://127.0.0.1:8093 .venv/bin/python \
        scripts/research/gis_relevance.py --portfolio <portfolio_v2.json>
If GEO_BASE_URL is unset, or the service is down, each probe reports GIS unavailable.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "geo" / "src"))

from platform_geo import GeoClient, GeoSettings  # noqa: E402
from platform_geo.errors import GeoUnavailable  # noqa: E402


def status(label: str, value) -> str:
    if isinstance(value, GeoUnavailable):
        return f"{label}: GIS unavailable ({value.kind})"
    return f"{label}: ok"


def holdings_tickers(path: Path) -> list[str]:
    doc = json.loads(path.read_text())
    net: dict[str, float] = {}
    for trade in doc["trades"]:
        sign = 1.0 if trade["action"].upper() == "BUY" else -1.0
        net[trade["ticker"]] = net.get(trade["ticker"], 0.0) + sign * float(
            trade["quantity"]
        )
    return sorted(t for t, qty in net.items() if qty > 1e-9)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--portfolio", type=Path, required=True)
    ap.add_argument(
        "--county", default="06037", help="sample county geoid for news and commute"
    )
    args = ap.parse_args()

    tickers = holdings_tickers(args.portfolio)
    print(f"open positions: {len(tickers)} tickers: {', '.join(tickers)}")

    with GeoClient(GeoSettings.from_env()) as geo:
        health = geo.health()
        print(
            status("health", health),
            "" if isinstance(health, GeoUnavailable) else health,
        )
        if isinstance(health, GeoUnavailable):
            return 0

        layers = geo.layers()
        if not isinstance(layers, GeoUnavailable):
            rows = layers["layers"]
            cats = sorted({r.get("category") for r in rows})
            print(f"layers: {len(rows)} across categories {cats}")
            for wanted in (
                "Hazards",
                "Economy",
                "Crime",
                "Scores · Vulnerability (high = bad)",
            ):
                ids = [r["id"] for r in rows if r.get("category") == wanted]
                print(f"  {wanted}: {ids}")
        else:
            print(status("layers", layers))

        ev = geo.live_events_status()
        if not isinstance(ev, GeoUnavailable):
            for name, s in ev["sources"].items():
                print(
                    f"live source {name}: refresh={s['refreshSeconds']}s "
                    f"stale={s['stale']} failures24h={s['failures24h']}"
                )
        else:
            print(status("live events", ev))

        news = geo.news("county", args.county, limit=5)
        print(
            status("news", news),
            ""
            if isinstance(news, GeoUnavailable)
            else f"topics={news.get('topics')} items={len(news.get('items', []))}",
        )

        commute = geo.commute(args.county)
        print(
            status("commute (county centroid)", commute),
            ""
            if isinstance(commute, GeoUnavailable)
            else f"lat/lon present={'lat' in commute}",
        )

        corr = geo.correlate("fred_unemployment", "fred_pcpi", level="county")
        print(
            status("correlate (cross-sectional, county)", corr),
            ""
            if isinstance(corr, GeoUnavailable)
            else f"n={corr.get('n')} r={corr.get('r')}",
        )

        # Returns are not a GIS input: correlate() takes two county indicators only.
        print(
            "correlate vs stock returns: not supported by GIS; needs a county-per-"
            "ticker join and a returns series"
        )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
