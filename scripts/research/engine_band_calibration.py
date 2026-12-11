"""Calibrate the production belief band spread on development names, then check it.

Research only. The acceptance target stays at 80% coverage. What changes is the
spread of the belief draws in runner.DRAW_SD, scaled by one factor k.

Protocol (same shape as the #67 study):
1. Basket: the 8 names in engine_backtest. Sorted; even positions are
   development, odd are held-out.
2. On development only, the smallest k in GRID whose p10-p90 band covers at least
   80% of market prices (positive fair values only) is chosen. If none reaches it,
   the largest k is chosen and flagged.
3. The chosen k is evaluated once on the held-out names, with a company-clustered
   bootstrap CI. Band width (median p90/p10) is recorded, because coverage alone
   rewards width.

    python scripts/research/engine_band_calibration.py --cache-dir DIR --price-cache DIR
"""

from __future__ import annotations

import argparse
import json
import random
import shutil
import sys
import time
from decimal import Decimal
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "packages" / "geometry" / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from band_coverage_study import _prepare_cache  # noqa: E402
from engine_backtest import DEFAULT_TICKERS, _offline, load_rates, origins  # noqa: E402
from nd_geometry.filings import SEC_FACTS_URL, cached_get, resolve_company  # noqa: E402
from nd_geometry.prices import fetch_prices  # noqa: E402

from app.api.valuation import runner  # noqa: E402

OUT = ROOT / "docs" / "research" / "engine-band-calibration" / "results.json"
GRID = (1.0, 2.0, 3.0, 4.0, 6.0, 8.0, 10.0)
TARGET = 0.8
BASE_SD = dict(runner.DRAW_SD)


def set_scale(k: float) -> None:
    for key, sd in BASE_SD.items():
        runner.DRAW_SD[key] = Decimal(str(sd)) * Decimal(str(k))


def coverage(rows: list[dict]) -> tuple[float, int]:
    usable = [
        r
        for r in rows
        if "p10" in r and r.get("p10") is not None and r["fair_value"] > 0
    ]
    if not usable:
        return float("nan"), 0
    hits = sum(r["p10"] <= r["market"] <= r["p90"] for r in usable)
    return hits / len(usable), len(usable)


def sharpness(rows: list[dict]) -> float | None:
    """Median p90/p10 over usable origins.

    Coverage alone rewards width. This measures what the band costs.
    """
    ratios = [
        r["p90"] / r["p10"]
        for r in rows
        if r.get("p10") and r.get("p90") and r["fair_value"] > 0 and r["p10"] > 0
    ]
    if not ratios:
        return None
    ratios.sort()
    return ratios[len(ratios) // 2]


def bootstrap_ci(
    rows: list[dict], draws: int = 2000, seed: int = 0
) -> tuple[float, float]:
    by: dict[str, list[bool]] = {}
    for r in rows:
        if r.get("p10") is None or r["fair_value"] <= 0:
            continue
        by.setdefault(r["ticker"], []).append(r["p10"] <= r["market"] <= r["p90"])
    names = list(by)
    if not names:
        return float("nan"), float("nan")
    rng = random.Random(seed)
    stats = []
    for _ in range(draws):
        pick = [rng.choice(names) for _ in names]
        flat = [h for n in pick for h in by[n]]
        stats.append(sum(flat) / len(flat))
    stats.sort()
    return stats[int(0.025 * draws)], stats[int(0.975 * draws) - 1]


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--cache-dir", type=Path, required=True)
    p.add_argument("--price-cache", type=Path, required=True)
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()
    t0 = time.time()
    ordered = sorted(t.upper() for t in DEFAULT_TICKERS)
    dev_names = set(ordered[0::2])
    held_names = set(ordered[1::2])
    rates = load_rates(args.price_cache.parent / "fred")
    work, manifest = _prepare_cache(args.cache_dir)
    per_name: dict[str, tuple[dict, object]] = {}
    try:
        for ticker in ordered:
            cik, symbol, _ = resolve_company(ticker, _offline, work)
            raw = json.loads(cached_get(SEC_FACTS_URL.format(cik=cik), _offline, work))
            prices = fetch_prices(symbol, range_="20y", cache_dir=args.price_cache)
            per_name[ticker] = (raw, prices)
    finally:
        shutil.rmtree(work, ignore_errors=True)

    sweep = []
    rows_by_k: dict[float, list[dict]] = {}
    for k in GRID:
        set_scale(k)
        rows: list[dict] = []
        for ticker, (raw, prices) in per_name.items():
            rows.extend(origins(ticker, raw, prices, rates))
        rows_by_k[k] = rows
        dev_rows = [r for r in rows if r["ticker"] in dev_names]
        cov, n = coverage(dev_rows)
        sweep.append(
            {
                "k": k,
                "dev_coverage_p10_p90": cov,
                "dev_n": n,
                "dev_median_p90_over_p10": sharpness(dev_rows),
            }
        )
        print(
            f"k={k}: dev coverage {cov:.3f} (n={n}) p90/p10 {sharpness(dev_rows)}",
            flush=True,
        )

    set_scale(1.0)
    met = [s for s in sweep if s["dev_coverage_p10_p90"] >= TARGET]
    if met:
        chosen = min(met, key=lambda s: s["k"])
        target_met = True
    else:
        chosen = max(sweep, key=lambda s: s["dev_coverage_p10_p90"])
        target_met = False
    k = chosen["k"]
    held_rows = [r for r in rows_by_k[k] if r["ticker"] in held_names]
    base_held = [r for r in rows_by_k[1.0] if r["ticker"] in held_names]
    cov, n = coverage(held_rows)
    lo, hi = bootstrap_ci(held_rows)
    base_cov, base_n = coverage(base_held)
    out = {
        "target": TARGET,
        "grid": list(GRID),
        "base_draw_sd": {key: str(v) for key, v in BASE_SD.items()},
        "development": sorted(dev_names),
        "held_out": sorted(held_names),
        "sweep": sweep,
        "chosen_k": k,
        "target_met_on_development": target_met,
        "held_out_coverage_p10_p90": cov,
        "held_out_ci95": [lo, hi],
        "held_out_n": n,
        "held_out_baseline_k1_coverage": base_cov,
        "held_out_baseline_n": base_n,
        "held_out_median_p90_over_p10": sharpness(held_rows),
        "held_out_baseline_median_p90_over_p10": sharpness(base_held),
        "sec_cache_files": len(manifest),
        "runtime_seconds": round(time.time() - t0, 1),
    }
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(out, indent=2, default=str))
    print(
        json.dumps(
            {
                key: out[key]
                for key in (
                    "chosen_k",
                    "target_met_on_development",
                    "held_out_coverage_p10_p90",
                    "held_out_ci95",
                    "held_out_baseline_k1_coverage",
                )
            },
            indent=2,
            default=str,
        )
    )


if __name__ == "__main__":
    main()
