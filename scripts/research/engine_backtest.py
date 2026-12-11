"""Production-engine backtest: erp_engine valuation against the market price.

Research only. Nothing is written to the platform database.

The production base case (app/api/valuation) is built from stored history. This
script rebuilds the same inputs from the offline SEC companyfacts cache, using only
filings public on each as-of date (no look-ahead), then calls the production
derive() and runner.run().

Simplifications, stated so they can be judged:
- Risk-free rate: the FRED DGS10 value on or before each as-of date (historical,
  from the public fredgraph CSV, cached under --price-cache's parent / fred).
- ERP is held at the stored Damodaran implied value (4.23%) at every origin. A
  historical ERP table is not cached; the ERP is the one discount input that does
  not vary by year.
- Beta is not stored historically; derive() uses its own fallback.
- Prices: Yahoo daily chart, cached under --price-cache (owner-approved research).

    python scripts/research/engine_backtest.py --cache-dir DIR --price-cache DIR
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sys
import time
from decimal import Decimal
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "packages" / "geometry" / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from band_coverage_study import _prepare_cache  # noqa: E402
from nd_geometry.filings import SEC_FACTS_URL, cached_get, resolve_company  # noqa: E402
from nd_geometry.prices import fetch_prices  # noqa: E402

from app.api.valuation.assumptions import Market, Unavailable, derive  # noqa: E402
from app.api.valuation.history import FLOW_TAGS, INSTANT_TAGS, Item, Year  # noqa: E402
from app.api.valuation.runner import belief, run  # noqa: E402

OUT = ROOT / "docs" / "research" / "engine-backtest" / "results.json"
DEFAULT_TICKERS = ("AAPL", "ADBE", "AMGN", "AMZN", "CAT", "COST", "CRM", "CSCO")
ERP = Decimal("0.0423")  # stored Damodaran implied ERP on 2026-12-10
FRED_DGS10 = "https://fred.stlouisfed.org/graph/fredgraph.csv?id=DGS10"


def load_rates(cache: Path) -> list[tuple[dt.date, Decimal]]:
    """Daily DGS10 observations (date, percent) from the FRED public CSV, cached on
    disk."""
    import csv
    import io
    import urllib.request

    path = cache / "DGS10.csv"
    if not path.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with urllib.request.urlopen(FRED_DGS10, timeout=60) as r:  # noqa: S310 - fixed URL
            path.write_bytes(r.read())
    out = []
    for row in csv.DictReader(io.StringIO(path.read_text())):
        if row["DGS10"] in ("", "."):
            continue
        out.append(
            (
                dt.date.fromisoformat(row["observation_date"]),
                Decimal(row["DGS10"]) / 100,
            )
        )
    return out


def rf_on(rates: list[tuple[dt.date, Decimal]], when: dt.date) -> Decimal | None:
    """Last observation on or before `when` (fraction)."""
    import bisect

    dates = [d for d, _ in rates]
    i = bisect.bisect_right(dates, when) - 1
    return rates[i][1] if i >= 0 else None


def _offline(url: str, *args, **kwargs) -> bytes:
    raise RuntimeError(f"offline: {url} is not in the SEC cache")


def _rows(raw: dict, tag: str) -> list[dict]:
    """Every USD fact for one us-gaap or dei tag, with its filing date."""
    for taxonomy in ("us-gaap", "dei"):
        block = raw.get("facts", {}).get(taxonomy, {}).get(tag)
        if block:
            return [
                {**f, "_tag": f"{taxonomy}:{tag}"}
                for unit in block.get("units", {}).values()
                for f in unit
            ]
    return []


def _latest_public(
    raw: dict, tags: list[str], kind: str, as_of: dt.date
) -> dict[dt.date, Item]:
    """Latest-filed value per period end for each tag in priority order, using only
    filings made by
    as_of. Kind is 'annual' (about one year), or 'instant' (balance sheet)."""
    out: dict[dt.date, Item] = {}
    for tag in tags:
        best: dict[dt.date, dict] = {}
        for f in _rows(raw, tag):
            filed = dt.date.fromisoformat(f["filed"])
            if filed > as_of:
                continue
            start, end = f.get("start"), f.get("end")
            if end is None:
                continue
            end_d = dt.date.fromisoformat(end)
            if kind == "instant":
                if start is not None:
                    continue
            else:
                if start is None:
                    continue
                days = (end_d - dt.date.fromisoformat(start)).days
                if not 350 <= days <= 380:
                    continue
            cur = best.get(end_d)
            if cur is None or filed > dt.date.fromisoformat(cur["filed"]):
                best[end_d] = f
        for end_d, f in best.items():
            out.setdefault(
                end_d, Item(Decimal(str(f["val"])), f["_tag"], f.get("accn", ""))
            )
    return out


def years_as_of(raw: dict, as_of: dt.date, max_years: int = 5) -> list[Year]:
    """Newest-first annual years up to as_of with revenue and operating income, as the
    production
    annual_history builds them, but from the cached facts."""
    flows = {k: _latest_public(raw, t, "annual", as_of) for k, t in FLOW_TAGS.items()}
    for end, pretax in flows["pretax"].items():
        interest = flows["interest_expense"].get(end)
        if end not in flows["ebit"] and interest is not None:
            flows["ebit"][end] = Item(
                pretax.value + interest.value,
                "derived:pretax+interest_expense",
                pretax.accession,
            )
    ends = sorted(
        (e for e in set(flows["revenue"]) & set(flows["ebit"]) if e <= as_of),
        reverse=True,
    )[:max_years]
    instants = {
        k: _latest_public(raw, t, "instant", as_of) for k, t in INSTANT_TAGS.items()
    }
    years: list[Year] = []
    for end in ends:
        y = Year(end)
        for key, series in flows.items():
            if end in series:
                y.items[key] = series[end]
        for key, series in instants.items():
            near = [d for d in series if abs((d - end).days) <= 10]
            if near:
                y.items[key] = series[min(near, key=lambda d: abs((d - end).days))]
        years.append(y)
    return years


def _annual_ends(raw: dict) -> list[tuple[dt.date, dt.date]]:
    """(fiscal year end, first filing date for it) for each annual revenue period."""
    first: dict[dt.date, dt.date] = {}
    for f in _rows(raw, "Revenues") + _rows(
        raw, "RevenueFromContractWithCustomerExcludingAssessedTax"
    ):
        if f.get("start") is None or f.get("end") is None:
            continue
        days = (
            dt.date.fromisoformat(f["end"]) - dt.date.fromisoformat(f["start"])
        ).days
        if not 350 <= days <= 380:
            continue
        end = dt.date.fromisoformat(f["end"])
        filed = dt.date.fromisoformat(f["filed"])
        first[end] = min(first.get(end, filed), filed)
    return sorted(first.items())


def _shares(raw: dict, as_of: dt.date) -> tuple[Decimal, str] | None:
    for tag in (
        "dei:EntityCommonStockSharesOutstanding",
        "WeightedAverageNumberOfDilutedSharesOutstanding",
    ):
        name = tag.split(":")[-1]
        public = [
            f for f in _rows(raw, name) if dt.date.fromisoformat(f["filed"]) <= as_of
        ]
        if public:
            latest = max(public, key=lambda f: f["filed"])
            return Decimal(str(latest["val"])), latest["filed"]
    return None


def origins(
    ticker: str, raw: dict, prices, rates, horizon_days: int = 365
) -> list[dict]:
    rows = []
    for end, filed in _annual_ends(raw):
        as_of = filed
        market_price = prices.price_on(as_of)
        if market_price is None:
            continue
        years = years_as_of(raw, as_of)
        if not years or years[0].end != end:
            continue
        sh = _shares(raw, as_of)
        if sh is None:
            continue
        count = sh[0] * Decimal(str(prices.split_factor_after(as_of)))
        rf = rf_on(rates, as_of)
        if rf is None:
            continue
        market = Market(
            rf=rf,
            rf_date=as_of,
            erp=ERP,
            erp_date=as_of,
            beta_raw=None,
            price=Decimal(str(market_price)),
            price_date=as_of,
        )
        try:
            a = derive(years, (count, as_of, "SEC companyfacts"), market, as_of)
            result = run(a, as_of, trace=False)
            fair = float(result.per_share.value)
            band = belief(a, as_of, seed=end.year)
        except (
            Unavailable,
            Exception,
        ) as error:  # one origin failing must not stop the study
            rows.append(
                {
                    "ticker": ticker,
                    "origin": end.isoformat(),
                    "error": f"{type(error).__name__}: {error}",
                }
            )
            continue
        later_date = as_of + dt.timedelta(days=horizon_days)
        later = prices.price_on(later_date) if later_date <= prices.last_date else None
        rows.append(
            {
                "ticker": ticker,
                "origin": end.isoformat(),
                "as_of": as_of.isoformat(),
                "market": float(market_price),
                "fair_value": fair,
                "p10": float(band.p10) if band else None,
                "p50": float(band.p50) if band else None,
                "p90": float(band.p90) if band else None,
                "forward_return": (later / market_price - 1) if later else None,
            }
        )
    return rows


def summarise(rows: list[dict]) -> dict:
    ok = [r for r in rows if "fair_value" in r]
    ratios = [r["fair_value"] / r["market"] for r in ok]
    banded = [r for r in ok if r["p10"] is not None]
    above = sum(r["market"] > r["p90"] for r in banded)
    below = sum(r["market"] < r["p10"] for r in banded)
    by: dict[str, list[float]] = {}
    for r in ok:
        by.setdefault(r["ticker"], []).append(r["fair_value"] / r["market"])
    positive = [r for r in ok if r["fair_value"] > 0]
    pos_ratios = [r["fair_value"] / r["market"] for r in positive]
    return {
        "origins": len(ok),
        "errors": len(rows) - len(ok),
        "negative_fair_value": len(ok) - len(positive),
        "median_fair_over_market_positive_only": median(pos_ratios)
        if pos_ratios
        else None,
        "median_fair_over_market": median(ratios) if ratios else None,
        "share_fair_below_market": sum(x < 1 for x in ratios) / len(ratios)
        if ratios
        else None,
        "market_above_p90": above / len(banded) if banded else None,
        "market_below_p10": below / len(banded) if banded else None,
        "market_inside_p10_p90": (len(banded) - above - below) / len(banded)
        if banded
        else None,
        "by_ticker": {
            t: {"n": len(v), "median_fair_over_market": median(v)}
            for t, v in sorted(by.items())
        },
    }


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--cache-dir", type=Path, required=True)
    p.add_argument("--price-cache", type=Path, required=True)
    p.add_argument("--tickers", nargs="*", default=list(DEFAULT_TICKERS))
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()
    args.price_cache.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    rates = load_rates(args.price_cache.parent / "fred")
    work, manifest = _prepare_cache(args.cache_dir)
    rows, notes = [], {}
    try:
        for ticker in args.tickers:
            try:
                cik, symbol, _ = resolve_company(ticker, _offline, work)
                raw = json.loads(
                    cached_get(SEC_FACTS_URL.format(cik=cik), _offline, work)
                )
                prices = fetch_prices(symbol, range_="20y", cache_dir=args.price_cache)
            except Exception as error:
                notes[ticker] = f"{type(error).__name__}: {error}"
                continue
            rows.extend(origins(symbol, raw, prices, rates))
    finally:
        shutil.rmtree(work, ignore_errors=True)
    summary = summarise(rows)
    out = {
        "tickers": args.tickers,
        "sec_cache_files": len(manifest),
        "assumptions": {
            "rf": "FRED DGS10 on or before each as-of date",
            "erp": str(ERP),
            "beta": "derive() fallback (not stored historically)",
        },
        "summary": summary,
        "notes": notes,
        "rows": rows,
        "runtime_seconds": round(time.time() - t0, 1),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=2, default=str))
    print(
        json.dumps(
            {
                "summary": summary,
                "notes": notes,
                "runtime_seconds": out["runtime_seconds"],
            },
            indent=2,
            default=str,
        )
    )


if __name__ == "__main__":
    main()
