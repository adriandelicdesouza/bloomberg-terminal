"""Revenue growth centring and width study (issue #360, follow-up).

The width-only study could not reach 80% revenue coverage on the development
half, and its PIT pattern (too high at h1, too low at h3) points at the growth
centre as well. This study sweeps a constant shift of the revenue growth range
together with its width:

1. Development half only. Other drivers stay at range_width 3.0.
2. Grid: revenue_shift in SHIFTS (applied to growth low/base/high) x
   revenue_width in WIDTHS.
3. Selection: among pairs whose pooled development revenue coverage at 80%
   reaches the target, choose the smallest width, then the smallest |shift|.
   If none reaches it, choose the pair with the highest coverage and flag it.
4. Held-out evaluation of the chosen pair, once, with per-metric
   company-clustered bootstrap.

    python scripts/research/revenue_centre_study.py --cache-dir DIR [--workers 4]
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
from revenue_band_study import METRICS, RANGE_WIDTH, REVENUE_GRID, _summary  # noqa: E402

OUT = ROOT / "docs" / "research" / "band-coverage" / "revenue-centre.json"
# Grid extended after pass 1: the pass-1 optimum sat at the -0.02 edge.
# Grid extended after pass 1: the pass-1 optimum sat at the -0.02 edge.
SHIFTS = (-0.04, -0.03, -0.02, -0.01, 0.0, 0.01, 0.02)
WIDTHS = REVENUE_GRID


def _run(args: tuple) -> tuple[tuple[float, float], object]:
    width, shift, tickers, cache, draws, horizons = args
    from nd_geometry.backtest import backtest_basket

    res = backtest_basket(
        tickers,
        range_width=RANGE_WIDTH,
        revenue_width=width,
        revenue_shift=shift,
        horizons=tuple(horizons),
        draws=draws,
        fetch=_offline_fetch,
        cache_dir=cache,
    )
    return (width, shift), res


def choose_pair(sweep: list[tuple[float, float, float]], target: float):
    """Pick (width, shift) from (width, shift, dev coverage) triples.

    Returns (width, shift, coverage, target_met).
    """
    ok = [s for s in sweep if s[2] >= target]
    if ok:
        w, sh, cov = min(ok, key=lambda s: (s[0], abs(s[1])))
        return w, sh, cov, True
    w, sh, cov = max(sweep, key=lambda s: s[2])
    return w, sh, cov, False


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--cache-dir", type=Path, required=True)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--out", type=Path, default=OUT)
    args = p.parse_args()

    from nd_geometry.calibration import split

    cfg = json.loads(BASKET.read_text())
    dev, held = split(cfg["tickers"])
    horizons, draws, target = cfg["horizons"], cfg["draws"], cfg["target_coverage"]
    work, manifest = _prepare_cache(args.cache_dir)
    t0 = time.time()
    try:
        jobs = [(w, s, dev, work, draws, horizons) for w in WIDTHS for s in SHIFTS]
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            dev_runs = dict(pool.map(_run, jobs))
        sweep = [
            (w, s, dev_runs[(w, s)].coverage(0.8, "revenue"))
            for w in WIDTHS
            for s in SHIFTS
        ]
        cw, cs, ccov, met = choose_pair(sweep, target)
        with ProcessPoolExecutor(max_workers=2) as pool:
            held_runs = dict(
                pool.map(
                    _run,
                    [
                        (cw, cs, held, work, draws, horizons),
                        (RANGE_WIDTH, 0.0, held, work, draws, horizons),
                    ],
                )
            )
        chosen = held_runs[(cw, cs)]
        baseline = held_runs[(RANGE_WIDTH, 0.0)]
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
            "shifts": list(SHIFTS),
            "widths": list(WIDTHS),
            "development_sweep": [
                {"revenue_width": w, "revenue_shift": s, "revenue_coverage_80": c}
                for w, s, c in sweep
            ],
            "chosen": {
                "revenue_width": cw,
                "revenue_shift": cs,
                "dev_revenue_coverage_80": ccov,
            },
            "target_met_on_development": met,
            "held_out_chosen": _summary(chosen),
            "held_out_baseline": _summary(baseline),
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
    result["runtime_seconds"] = round(time.time() - t0, 1)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, default=str))
    print(
        json.dumps(
            {
                k: result[k]
                for k in ("chosen", "target_met_on_development", "runtime_seconds")
            },
            indent=2,
        )
    )
    for w, s, c in sweep:
        print(f"w={w} shift={s:+.2f} dev_rev_cov={c:.3f}")
    print(
        "held-out chosen revenue:",
        result["held_out_chosen"]["revenue"]["coverage_80"],
        result["held_out_chosen"]["revenue"]["ci95"],
    )
    for m in METRICS:
        print(
            m,
            "chosen",
            round(result["held_out_chosen"][m]["coverage_80"], 3),
            "baseline",
            round(result["held_out_baseline"][m]["coverage_80"], 3),
        )


if __name__ == "__main__":
    main()
