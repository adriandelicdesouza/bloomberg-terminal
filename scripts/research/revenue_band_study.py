"""Recalibrate the revenue growth and fade belief ranges (issue #360).

Decision #277, option 1. Follows the pre-registered protocol in
docs/research/band-coverage.md:

1. Development half only. The other drivers stay at range_width 3.0 (the width
   the protocol chose), so EBIT and the cash-flow proxy keep their belief ranges.
   Only ``revenue_width`` (growth and fade half-widths) is swept.
2. The smallest revenue width whose pooled revenue coverage at 80% reaches the
   target is chosen (``choose_width``). If none does, the largest is chosen and
   flagged.
3. The chosen width is evaluated once on the held-out half, with company-clustered
   bootstrap intervals per metric. The baseline (revenue_width 3.0) is the same
   run as before #360.

Offline: reads SEC companyfacts bodies from ``--cache-dir``; nothing is fetched.

    python scripts/research/revenue_band_study.py --cache-dir DIR [--workers 4]
"""

from __future__ import annotations

import argparse
import json
import shutil
import sys
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(ROOT / "packages" / "geometry" / "src"))

from band_coverage_study import BASKET, _offline_fetch, _prepare_cache  # noqa: E402

OUT = ROOT / "docs" / "research" / "band-coverage" / "revenue-width.json"
RANGE_WIDTH = (
    3.0  # the width the pre-registered protocol chose; held fixed for all drivers
)
# Grid: the pre-registered widths, plus 4.0 and 6.0 (exploratory, as in the #67 study).
REVENUE_GRID = (1.0, 1.5, 2.0, 3.0, 4.0, 6.0)
METRICS = ("revenue", "ebit", "cash_flow_proxy")


def _run(args: tuple) -> tuple[float, object]:
    revenue_width, tickers, cache, draws, horizons = args
    from nd_geometry.backtest import backtest_basket

    res = backtest_basket(
        tickers,
        range_width=RANGE_WIDTH,
        revenue_width=revenue_width,
        horizons=tuple(horizons),
        draws=draws,
        fetch=_offline_fetch,
        cache_dir=cache,
    )
    return revenue_width, res


def _only(res, metric: str):
    from nd_geometry.backtest import BacktestResult

    return BacktestResult(tuple(r for r in res.rows if r.metric == metric), {})


def _summary(res) -> dict:
    from nd_geometry.calibration import company_bootstrap_coverage

    out: dict = {"skipped": len(res.skipped)}
    for metric in METRICS:
        sub = _only(res, metric)
        cov, lo, hi = company_bootstrap_coverage(sub, 0.8)
        entry = {
            "n": len(sub.rows),
            "coverage_80": cov,
            "ci95": [lo, hi],
            "by_horizon": {},
        }
        for h in (1, 2, 3):
            rows = sub.select(None, h)
            if not rows:
                continue
            entry["by_horizon"][str(h)] = {
                "n": len(rows),
                "coverage_80": sub.coverage(0.8, None, h),
                "mean_pit": sub.mean_pit(None, h),
                "share_below_p10": sum(r.pit < 0.1 for r in rows) / len(rows),
                "share_above_p90": sum(r.pit > 0.9 for r in rows) / len(rows),
            }
        out[metric] = entry
    return out


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--cache-dir", type=Path, required=True)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()

    from nd_geometry.calibration import choose_width, split

    cfg = json.loads(BASKET.read_text())
    dev, held = split(cfg["tickers"])
    horizons, draws, target = cfg["horizons"], cfg["draws"], cfg["target_coverage"]
    work, manifest = _prepare_cache(args.cache_dir)
    t0 = time.time()
    try:
        jobs = [(w, dev, work, draws, horizons) for w in REVENUE_GRID]
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            dev_runs = dict(pool.map(_run, jobs))
        sweep = [(w, dev_runs[w].coverage(0.8, "revenue")) for w in REVENUE_GRID]
        choice = choose_width(sweep, target)
        with ProcessPoolExecutor(max_workers=2) as pool:
            held_runs = dict(
                pool.map(
                    _run,
                    [
                        (choice.width, held, work, draws, horizons),
                        (RANGE_WIDTH, held, work, draws, horizons),
                    ],
                )
            )
        chosen = held_runs[choice.width]
        baseline = held_runs[RANGE_WIDTH]
        result = {
            "issue": 360,
            "basket": {
                "development": dev,
                "held_out": held,
                "draws": draws,
                "horizons": horizons,
            },
            "cache_files": len(manifest),
            "range_width_other_drivers": RANGE_WIDTH,
            "development_revenue_sweep": [
                {"revenue_width": w, "revenue_coverage_80": c} for w, c in sweep
            ],
            "chosen_revenue_width": choice.width,
            "target_met_on_development": choice.target_met,
            "held_out_chosen": _summary(chosen),
            "held_out_baseline_revenue_width_3": _summary(baseline),
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
    result["runtime_seconds"] = round(time.time() - t0, 1)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
