"""Run the pre-registered signal validation (docs/CALIBRATION_PROTOCOL.md, issue #45).

Signal: sign(DCF p50 / market price - 1) on each 10-K filing date, from the same basket as the
width calibration, at the width the calibration chose. Entered at the next close, held 5, 10 and
20 trading days, scored from 2024-01-01 at 0 and 10 bps per side. Writes
docs/calibration/signal.json.

    ND_SEC_USER_AGENT='Your Name you@example.com' PYTHONPATH=src python scripts/validate_signal.py
"""

import json
from datetime import date
from pathlib import Path

from nd_geometry.backtest import price_check
from nd_geometry.filings import SEC_FACTS_URL, cached_get, http_get, resolve_company
from nd_geometry.prices import fetch_prices
from options_platform.signals.validation import DailyCloses, score_events

ROOT = Path(__file__).resolve().parents[1]
OOS_START = date(2024, 1, 1)


def main() -> None:
    cfg = json.loads((ROOT / "config" / "calibration_basket.json").read_text())
    width = json.loads((ROOT / "docs" / "calibration" / "results.json").read_text())["chosen_width"]
    prices, signals, skipped = [], {}, {}
    for ticker in cfg["tickers"]:
        try:
            cik, symbol, _ = resolve_company(ticker, http_get, ROOT / "data" / "raw" / "sec")
            raw = json.loads(
                cached_get(SEC_FACTS_URL.format(cik=cik), http_get, ROOT / "data" / "raw" / "sec")
            )
            history = fetch_prices(symbol, cache_dir=ROOT / "data" / "raw" / "prices")
            rows = price_check(raw, history, symbol, draws=cfg["draws"], range_width=width)
        except Exception as error:  # one name failing must not sink the basket
            skipped[ticker] = f"{type(error).__name__}: {error}"
            continue
        prices.append(DailyCloses(symbol, history.dates, history.closes))
        signals[symbol] = {r.as_of: 0.5 - r.pit for r in rows}  # market below p50 -> long
    longs = sum(v > 0 for sig in signals.values() for d, v in sig.items() if d >= OOS_START)
    shorts = sum(v < 0 for sig in signals.values() for d, v in sig.items() if d >= OOS_START)
    out = {
        "range_width": width,
        "oos_start": OOS_START.isoformat(),
        "signals_long": longs,
        "signals_short": shorts,
        "skipped": skipped,
        "results": {},
    }
    for bps in (0, 10):
        res = score_events(prices, signals, oos_start=OOS_START, cost_bps=bps)
        out["results"][f"{bps}_bps"] = {
            str(h): {k: v for k, v in r.__dict__.items()} for h, r in res.items()
        }
    target = ROOT / "docs" / "calibration" / "signal.json"
    target.write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
