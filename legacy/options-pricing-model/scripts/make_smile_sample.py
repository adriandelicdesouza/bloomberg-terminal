"""Write the synthetic sample chain for the volatility smile module.

The prices come from BSM with a known skew, so the smile should recover it. Two quotes are broken on purpose
(a zero bid and a crossed market) so the sample shows the data-quality warnings. Nothing here is market data.
Run from the repository root:  .venv/bin/python scripts/make_smile_sample.py
"""

import csv
import math
from datetime import datetime
from pathlib import Path

from options_platform.domain import OptionType
from options_platform.pricing.bsm import bsm_price

SPOT, RATE, DIV = 100.0, 0.04, 0.01
QUOTE, EXPIRY = "2026-11-13T10:00:00", "2026-12-18T16:00:00"
OUT = Path(__file__).resolve().parents[1] / "data" / "samples" / "smile_synthetic.csv"


def vol(k: float, t: float) -> float:
    f = SPOT * math.exp((RATE - DIV) * t)
    x = math.log(k / f)
    return 0.22 - 0.12 * x + 0.9 * x * x


def main() -> None:
    t = (datetime.fromisoformat(EXPIRY) - datetime.fromisoformat(QUOTE)).total_seconds() / (365 * 24 * 3600)
    rows = []
    strikes = [80 + 2.5 * i for i in range(17)]
    for k in strikes:
        sig = vol(k, t)
        c = bsm_price(SPOT, k, t, RATE, sig, OptionType.CALL, DIV)
        p = bsm_price(SPOT, k, t, RATE, sig, OptionType.PUT, DIV)
        row = {"strike": k,
               "call_bid": round(c * 0.99, 4), "call_ask": round(c * 1.01, 4),
               "put_bid": round(p * 0.99, 4), "put_ask": round(p * 1.01, 4)}
        rows.append(row)
    # Deliberately broken quotes: a zero bid on a far OTM put, and a crossed call market.
    rows[0]["put_bid"], rows[0]["put_ask"] = 0.0, 0.05
    rows[-4]["call_bid"], rows[-4]["call_ask"] = rows[-4]["call_ask"] + 0.2, rows[-4]["call_bid"]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with OUT.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["quote_date", "expiry", "strike", "call_bid", "call_ask", "put_bid", "put_ask",
                         "spot", "risk_free_rate", "dividend_yield"])
        for row in rows:
            writer.writerow([QUOTE, EXPIRY, row["strike"], row["call_bid"], row["call_ask"],
                             row["put_bid"], row["put_ask"], SPOT, RATE, DIV])
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
