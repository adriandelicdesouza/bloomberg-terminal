"""Valuation backtest: where the market price sat against the model's value, at each past year-end.

Research only. Nothing here is stored in the platform database.

- Filings: the offline SEC companyfacts cache (no network for filings).
- Prices: Yahoo daily chart via nd_geometry.prices.fetch_prices, cached under --price-cache. The owner
  approved yfinance-family price data for this research (2026-12-10); its terms are the owner's call.
- Model: nd_geometry.backtest.price_check, the same belief DCF the geometry package uses.
  Caveat: this is the geometry DCF, not the production erp_engine valuation. Read the result as a
  test of the belief model's structure, not of the production base case.

    python scripts/research/valuation_backtest.py --cache-dir DIR --price-cache DIR [--tickers ...]
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from statistics import median

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "geometry" / "src"))

from nd_geometry.backtest import price_check, price_rank_correlation  # noqa: E402
from nd_geometry.filings import SEC_FACTS_URL, cached_get, resolve_company  # noqa: E402
from nd_geometry.prices import fetch_prices  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent))
from band_coverage_study import _prepare_cache  # noqa: E402

OUT = ROOT / "docs" / "research" / "valuation-backtest" / "results.json"
DEFAULT_TICKERS = ("AAPL", "ADBE", "AMGN", "AMZN", "CAT", "COST", "CRM", "CSCO")


def _offline(url: str, *args, **kwargs) -> bytes:
    raise RuntimeError(f"offline: {url} is not in the SEC cache")


def run(tickers, sec_cache: Path, price_cache: Path, draws: int) -> dict:
    rows = []
    notes: dict[str, str] = {}
    for ticker in tickers:
        try:
            cik, symbol, _ = resolve_company(ticker, _offline, sec_cache)
            raw = json.loads(
                cached_get(SEC_FACTS_URL.format(cik=cik), _offline, sec_cache)
            )
            prices = fetch_prices(symbol, range_="20y", cache_dir=price_cache)
        except Exception as error:  # one name failing must not sink the study
            notes[ticker] = f"{type(error).__name__}: {error}"
            continue
        got = price_check(raw, prices, ticker=symbol, draws=draws)
        if not got:
            notes[ticker] = "no origin with both a filing and a price"
        rows.extend(got)
    return {"rows": rows, "notes": notes}


def summarise(rows) -> dict:
    ratios = [r.p50 / r.market_price for r in rows if r.market_price]
    below_p10 = sum(r.pit < 0.1 for r in rows)
    above_p90 = sum(r.pit > 0.9 for r in rows)
    inside = len(rows) - below_p10 - above_p90
    by_ticker: dict[str, dict] = {}
    for r in rows:
        t = by_ticker.setdefault(r.ticker, {"n": 0, "ratios": []})
        t["n"] += 1
        t["ratios"].append(r.p50 / r.market_price)
    corr, n_corr = price_rank_correlation(rows)
    return {
        "origins": len(rows),
        "market_inside_p10_p90": inside / len(rows) if rows else None,
        "market_above_p90": above_p90 / len(rows) if rows else None,
        "market_below_p10": below_p10 / len(rows) if rows else None,
        "median_p50_over_market": median(ratios) if ratios else None,
        "share_p50_below_market": sum(x < 1 for x in ratios) / len(ratios)
        if ratios
        else None,
        "rank_correlation_pit_vs_next_year_return": {"rho": corr, "n": n_corr},
        "by_ticker": {
            t: {"n": v["n"], "median_p50_over_market": median(v["ratios"])}
            for t, v in sorted(by_ticker.items())
        },
    }


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument(
        "--cache-dir", type=Path, required=True, help="SEC companyfacts cache"
    )
    p.add_argument(
        "--price-cache", type=Path, required=True, help="price cache (outside the repo)"
    )
    p.add_argument("--tickers", nargs="*", default=list(DEFAULT_TICKERS))
    p.add_argument("--draws", type=int, default=2000)
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()
    args.price_cache.mkdir(parents=True, exist_ok=True)
    t0 = time.time()
    # Offline SEC reads need refreshed mtimes on a copy, as in band_coverage_study.
    work, manifest = _prepare_cache(args.cache_dir)
    try:
        result = run(args.tickers, work, args.price_cache, args.draws)
    finally:
        import shutil

        shutil.rmtree(work, ignore_errors=True)
    summary = summarise(result["rows"])
    out = {
        "tickers": args.tickers,
        "draws": args.draws,
        "sec_cache_files": len(manifest),
        "summary": summary,
        "notes": result["notes"],
        "rows": [
            {
                "ticker": r.ticker,
                "origin": r.origin.isoformat(),
                "as_of": r.as_of.isoformat(),
                "market": r.market_price,
                "p10": r.p10,
                "p50": r.p50,
                "p90": r.p90,
                "pit": r.pit,
                "forward_return": r.forward_return,
            }
            for r in result["rows"]
        ],
        "runtime_seconds": round(time.time() - t0, 1),
        "price_source": "Yahoo daily chart (owner-approved research use, 2026-12-10)",
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=2, default=str))
    print(
        json.dumps(
            {k: out[k] for k in ("summary", "notes", "runtime_seconds")},
            indent=2,
            default=str,
        )
    )


if __name__ == "__main__":
    main()
