"""Archive today's option chains so a point-in-time history builds up (issue #8, #36).

No free source of historical chains was usable (see docs/DECISIONS.md), so this collects them
going forward. For each ticker in the calibration basket it saves the nearest expiries as one
gzipped CSV per ticker per day under data/raw/chains/, with the quote time and spot beside the
chain. Run once per trading day after the close:

    PYTHONPATH=src python scripts/snapshot_chains.py [--expiries 4] [TICKER ...]
"""

import argparse
import json
import time
import warnings
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd
import yfinance as yf

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "data" / "raw" / "chains"


def snapshot(ticker: str, n_expiries: int, day: str) -> int:
    target = OUT / ticker / f"{day}.csv.gz"
    if target.exists():
        return 0
    tk = yf.Ticker(ticker)
    hist = tk.history(period="5d")
    if hist.empty:
        raise RuntimeError("no price history")
    spot = float(hist["Close"].iloc[-1])
    stamp = datetime.now(UTC).isoformat(timespec="seconds")
    frames = []
    for expiry in tk.options[:n_expiries]:
        chain = tk.option_chain(expiry)
        for kind, df in (("call", chain.calls), ("put", chain.puts)):
            frame = df[["strike", "bid", "ask", "lastPrice", "volume", "openInterest",
                        "impliedVolatility", "lastTradeDate"]].copy()
            frame.insert(0, "type", kind)
            frame.insert(0, "expiry", expiry)
            frames.append(frame)
        time.sleep(0.5)
    out = pd.concat(frames, ignore_index=True)
    out["ticker"], out["spot"], out["snapshot_utc"] = ticker, spot, stamp
    target.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(target, index=False, compression="gzip")
    return len(out)


def main() -> None:
    warnings.filterwarnings("ignore")
    ap = argparse.ArgumentParser()
    ap.add_argument("tickers", nargs="*")
    ap.add_argument("--expiries", type=int, default=4)
    args = ap.parse_args()
    tickers = args.tickers or json.loads(
        (ROOT / "config" / "calibration_basket.json").read_text()
    )["tickers"]
    day = datetime.now(UTC).date().isoformat()
    for ticker in tickers:
        try:
            rows = snapshot(ticker.replace(".", "-"), args.expiries, day)
            print(f"{ticker}: {rows} rows")
        except Exception as error:  # one ticker failing must not stop the others
            print(f"{ticker}: skipped ({type(error).__name__}: {error})")
        time.sleep(1)


if __name__ == "__main__":
    main()