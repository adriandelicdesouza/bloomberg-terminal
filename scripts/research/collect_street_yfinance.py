# ruff: noqa: E501
"""Collect street fields for the valuation-accuracy batch from yfinance (research only).

Requires the optional package `yfinance` installed outside the project dependencies.
Raw responses go to data/valuation-accuracy/raw/yfinance (git-ignored). The summary
written to docs/research/valuation-accuracy/street_yfinance.json keeps source, retrieval
time and as-of for every value, and an explicit reason for every unavailable value.

Yahoo's terms restrict automated collection. The owner accepted that risk for this
research use; see docs/spec/data-sources.md.
"""

from __future__ import annotations

import json
import sys
from datetime import UTC, datetime
from pathlib import Path

import yfinance as yf

ROOT = Path(__file__).resolve().parents[2]
BATCH = ROOT / "docs" / "research" / "valuation-accuracy" / "batch.json"
RAW = ROOT / "data" / "valuation-accuracy" / "raw" / "yfinance"
OUT = ROOT / "docs" / "research" / "valuation-accuracy" / "street_yfinance.json"
SOURCE = "Yahoo Finance via yfinance (unofficial; owner-accepted terms risk)"


def _num(v):
    return v if isinstance(v, (int, float)) and v == v else None


def field(value, *, retrieved, as_of, reason):
    if value is None:
        return {"status": "unavailable", "reason": reason}
    return {
        "status": "available",
        "value": str(value),
        "source": SOURCE,
        "retrieved_at": retrieved,
        "as_of": as_of,
    }


def collect_one(ticker: str, retrieved: str) -> dict:
    t = yf.Ticker(ticker)
    raw = {}
    try:
        raw["analyst_price_targets"] = {
            k: _num(v) for k, v in (t.analyst_price_targets or {}).items()
        }
    except Exception as exc:  # noqa: BLE001 - recorded, never guessed
        raw["analyst_price_targets_error"] = f"{type(exc).__name__}: {exc}"
    try:
        info = t.info or {}
    except Exception as exc:  # noqa: BLE001
        info = {}
        raw["info_error"] = f"{type(exc).__name__}: {exc}"
    raw["info_subset"] = {
        k: info.get(k)
        for k in (
            "numberOfAnalystOpinions",
            "targetMeanPrice",
            "targetHighPrice",
            "targetLowPrice",
            "targetMedianPrice",
            "currency",
            "recommendationMean",
            "forwardEps",
            "trailingEps",
            "totalRevenue",
            "marketCap",
        )
    }
    try:
        eps = t.earnings_estimate
        raw["earnings_estimate"] = (
            None
            if eps is None or eps.empty
            else json.loads(eps.reset_index().to_json(orient="records"))
        )
    except Exception as exc:  # noqa: BLE001
        raw["earnings_estimate_error"] = f"{type(exc).__name__}: {exc}"
    try:
        rev = t.revenue_estimate
        raw["revenue_estimate"] = (
            None
            if rev is None or rev.empty
            else json.loads(rev.reset_index().to_json(orient="records"))
        )
    except Exception as exc:  # noqa: BLE001
        raw["revenue_estimate_error"] = f"{type(exc).__name__}: {exc}"
    (RAW / f"{ticker}.json").write_text(json.dumps(raw, indent=2, default=str) + "\n")

    apt = raw.get("analyst_price_targets", {})
    mean_pt = apt.get("mean")
    nopin = info.get("numberOfAnalystOpinions")
    fields = {
        "price_target_mean": field(
            mean_pt,
            retrieved=retrieved,
            as_of=retrieved[:10],
            reason=raw.get(
                "analyst_price_targets_error", "no analyst price target returned"
            ),
        ),
        "price_target_high": field(
            apt.get("high"),
            retrieved=retrieved,
            as_of=retrieved[:10],
            reason="no analyst price target returned",
        ),
        "price_target_low": field(
            apt.get("low"),
            retrieved=retrieved,
            as_of=retrieved[:10],
            reason="no analyst price target returned",
        ),
        "analyst_count": field(
            nopin,
            retrieved=retrieved,
            as_of=retrieved[:10],
            reason="numberOfAnalystOpinions not returned",
        ),
    }
    eps_row = next(
        (r for r in (raw.get("earnings_estimate") or []) if r.get("period") == "0y"),
        None,
    )
    rev_row = next(
        (r for r in (raw.get("revenue_estimate") or []) if r.get("period") == "0y"),
        None,
    )
    fields["eps_current_year_avg"] = field(
        eps_row.get("avg") if eps_row else None,
        retrieved=retrieved,
        as_of=retrieved[:10],
        reason=raw.get(
            "earnings_estimate_error", "no current-year EPS estimate returned"
        ),
    )
    fields["revenue_current_year_avg"] = field(
        rev_row.get("avg") if rev_row else None,
        retrieved=retrieved,
        as_of=retrieved[:10],
        reason=raw.get(
            "revenue_estimate_error", "no current-year revenue estimate returned"
        ),
    )
    return fields


def main() -> int:
    RAW.mkdir(parents=True, exist_ok=True)
    batch = json.loads(BATCH.read_text())
    retrieved = datetime.now(UTC).isoformat(timespec="seconds")
    rows = []
    for m in batch["members"]:
        try:
            fields = collect_one(m["ticker"], retrieved)
        except Exception as exc:  # noqa: BLE001
            reason = f"yfinance failed: {type(exc).__name__}"
            fields = {
                k: {"status": "unavailable", "reason": reason}
                for k in (
                    "price_target_mean",
                    "price_target_high",
                    "price_target_low",
                    "analyst_count",
                    "eps_current_year_avg",
                    "revenue_current_year_avg",
                )
            }
        rows.append({"ticker": m["ticker"], "split": m["split"], "street": fields})
        print(m["ticker"], flush=True)
    avail = {
        k: sum(1 for r in rows if r["street"][k]["status"] == "available")
        for k in rows[0]["street"]
    }
    OUT.write_text(
        json.dumps(
            {
                "source": SOURCE,
                "retrieved_at": retrieved,
                "batch_seed": batch["seed"],
                "tickers": len(rows),
                "available_counts": avail,
                "rows": rows,
            },
            indent=2,
        )
        + "\n"
    )
    print(json.dumps(avail))
    return 0


if __name__ == "__main__":
    sys.exit(main())
