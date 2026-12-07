"""Issue #67: out-of-sample coverage of the DCF belief bands on current geometry.

Repeats the pre-registered width calibration of options-pricing-model #51 / #8
(legacy/options-pricing-model/docs/calibration/CALIBRATION_PROTOCOL.md) and adds
diagnostics the protocol does not report. Research only: it writes results under
docs/research/band-coverage/ and changes no geometry source.

Offline by design. SEC companyfacts bodies are read from a cache directory (the
nd_geometry.filings layout: sha1 of the URL + .bin). Nothing is fetched. The cache is
copied to a temporary directory with refreshed mtimes, because cached_get refetches
entries older than 24 h and an offline fetch would otherwise skip companies. Companies
skipped for lack of cache appear in the "skipped" fields of the output.

Usage (repository root, shared venv, worktree sources on PYTHONPATH):
    python scripts/research/band_coverage_study.py --cache-dir DIR [--workers 4]

Stages (default: all):
    protocol     pre-registered width sweep on the development half, width chosen by
                 the protocol rule, one held-out pass at that width
    diagnostics  held-out coverage by metric and horizon, PIT tails, and an extended
                 width grid (exploratory, not pre-registered)
    engine       checks that the backtest never calls EngineValuator (patched to fail)
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BASKET = (
    ROOT / "legacy" / "options-pricing-model" / "config" / "calibration_basket.json"
)
OUT_DIR = ROOT / "docs" / "research" / "band-coverage"
EXTENDED_WIDTHS = (4.0, 6.0)  # exploratory: beyond the pre-registered grid


def _offline_fetch(url: str, *args, **kwargs) -> bytes:
    raise RuntimeError(f"offline study: {url} is not in the cache")


def _prepare_cache(cache_dir: Path) -> tuple[Path, dict[str, str]]:
    """Copy the cache to a temp directory, refresh mtimes, and hash each file."""
    work = Path(tempfile.mkdtemp(prefix="bbt67-sec-"))
    manifest: dict[str, str] = {}
    now = time.time()
    for src in sorted(cache_dir.glob("*.bin")):
        dst = work / src.name
        shutil.copyfile(src, dst)
        os.utime(dst, (now, now))
        manifest[src.name] = hashlib.sha256(src.read_bytes()).hexdigest()
    return work, manifest


def _run_width(args: tuple) -> tuple[float, object]:
    width, tickers, cache, draws, horizons = args
    from nd_geometry.backtest import backtest_basket

    res = backtest_basket(
        tickers,
        range_width=width,
        horizons=tuple(horizons),
        draws=draws,
        fetch=_offline_fetch,
        cache_dir=cache,
    )
    return width, res


def _pool_runs(jobs: list[tuple], workers: int) -> dict[float, object]:
    with ProcessPoolExecutor(max_workers=workers) as pool:
        return dict(pool.map(_run_width, jobs))


def _rows_summary(res) -> dict:
    out = {"forecasts": len(res.rows), "skipped": res.skipped}
    if not res.rows:
        return out
    for metric in ("revenue", "ebit", "cash_flow_proxy"):
        for h in (1, 2, 3):
            rows = res.select(metric, h)
            if not rows:
                continue
            out[f"{metric}_h{h}"] = {
                "n": len(rows),
                "coverage_80": res.coverage(0.8, metric, h),
                "coverage_50": res.coverage(0.5, metric, h),
                "mean_pit": res.mean_pit(metric, h),
                "share_below_p10": sum(r.pit < 0.1 for r in rows) / len(rows),
                "share_above_p90": sum(r.pit > 0.9 for r in rows) / len(rows),
            }
    return out


def _engine_check(cache: Path, ticker: str) -> dict:
    """Backtest one company with EngineValuator.value patched to fail.

    Passing means the backtest forecast path never reaches erp_engine."""
    import nd_geometry.valuator as valuator_mod
    from nd_geometry.backtest import backtest_company
    from nd_geometry.filings import SEC_FACTS_URL, cached_get, resolve_company

    cik, symbol, _ = resolve_company(ticker, _offline_fetch, cache)
    raw = json.loads(cached_get(SEC_FACTS_URL.format(cik=cik), _offline_fetch, cache))

    def _refuse(*a, **k):
        raise AssertionError("EngineValuator was called by the backtest")

    original = valuator_mod.EngineValuator.value
    valuator_mod.EngineValuator.value = _refuse
    try:
        res = backtest_company(raw, symbol, draws=300, range_width=3.0)
        ok = True
    except AssertionError:
        ok = False
    finally:
        valuator_mod.EngineValuator.value = original
    return {
        "ticker": symbol,
        "engine_free": ok,
        "forecasts": len(res.rows) if ok else 0,
    }


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--cache-dir", type=Path, required=True)
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--stages", default="protocol,diagnostics,engine")
    p.add_argument("--out", type=Path, default=OUT_DIR / "results.json")
    args = p.parse_args()

    sys.path.insert(0, str(ROOT / "packages" / "geometry" / "src"))
    from nd_geometry.calibration import choose_width, company_bootstrap_coverage, split

    cfg = json.loads(BASKET.read_text())
    dev, held = split(cfg["tickers"])
    horizons, draws, target = cfg["horizons"], cfg["draws"], cfg["target_coverage"]
    stages = set(args.stages.split(","))
    work, manifest = _prepare_cache(args.cache_dir)
    result: dict = {
        "basket": cfg,
        "development": dev,
        "held_out": held,
        "cache_files": len(manifest),
        "cache_sha256": manifest,
        "run_started": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }
    t0 = time.time()
    try:
        if "protocol" in stages:
            grid = [float(w) for w in cfg["widths"]]
            runs = _pool_runs(
                [(w, dev, work, draws, horizons) for w in grid], args.workers
            )
            sweep = [(w, runs[w].coverage(0.8)) for w in grid]
            choice = choose_width(sweep, target)
            held_res = _pool_runs([(choice.width, held, work, draws, horizons)], 1)[
                choice.width
            ]
            cov, lo, hi = company_bootstrap_coverage(held_res, 0.8)
            result["protocol"] = {
                "development_sweep": [{"width": w, "coverage_80": c} for w, c in sweep],
                "chosen_width": choice.width,
                "target_met_on_development": choice.target_met,
                "held_out_coverage_80": cov,
                "held_out_ci95": [lo, hi],
                "held_out_forecasts": len(held_res.rows),
                "held_out_skipped": held_res.skipped,
                "held_out_by_metric": _rows_summary(held_res),
            }
            result["_held_res_chosen"] = held_res  # for diagnostics, not serialised

        if "diagnostics" in stages:
            if "protocol" not in stages:
                raise SystemExit("diagnostics needs the protocol stage")
            ext = _pool_runs(
                [(w, dev, work, draws, horizons) for w in EXTENDED_WIDTHS], args.workers
            )
            ext_sweep = [(w, runs[w].coverage(0.8)) for w in grid] + [
                (w, ext[w].coverage(0.8)) for w in EXTENDED_WIDTHS
            ]
            ext_choice = choose_width(ext_sweep, target)
            held_ext = _pool_runs([(ext_choice.width, held, work, draws, horizons)], 1)[
                ext_choice.width
            ]
            ecov, elo, ehi = company_bootstrap_coverage(held_ext, 0.8)
            result["diagnostics"] = {
                "extended_development_sweep": [
                    {"width": w, "coverage_80": c} for w, c in ext_sweep
                ],
                "extended_choice_width": ext_choice.width,
                "extended_target_met_on_development": ext_choice.target_met,
                "extended_held_out_coverage_80": ecov,
                "extended_held_out_ci95": [elo, ehi],
                "held_out_at_chosen_by_metric": _rows_summary(
                    result.pop("_held_res_chosen")
                ),
                "held_out_extended_by_metric": _rows_summary(held_ext),
            }

        if "engine" in stages:
            result["engine_check"] = [_engine_check(work, t) for t in held[:3]]
    finally:
        shutil.rmtree(work, ignore_errors=True)

    result.pop("_held_res_chosen", None)
    result["runtime_seconds"] = round(time.time() - t0, 1)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, default=str))
    print(json.dumps(result, indent=2, default=str))


if __name__ == "__main__":
    main()
