"""Protocol v2 revenue band study (issue #277). See docs/research/band-coverage-v2-protocol.md.

Parameters are fixed by the protocol and are not searched:
  width 6.0 (ADOPTED_REVENUE_WIDTH), shift 0, centre mix w = 0.5 with prior 0.05.

Modes:
  --dev         development companies only (cached SEC companies outside the v1 basket
                with at least 3 annual revenue observations, ascending ticker order).
                Runs v2 and the v1 adopted setting for comparison. No held-out data.
  --held-out F  the held-out run, once. F is the owner-approved ticker list (one per
                line). Refuses to run if the output already exists.

    python scripts/research/revenue_band_v2.py --cache-dir DIR --dev [--workers 4]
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
from revenue_band_study import METRICS, RANGE_WIDTH, _summary  # noqa: E402

OUT_DIR = ROOT / "docs" / "research" / "band-coverage"
V2_WIDTH = 6.0
V2_MIX = (0.5, 0.05)
V1_SHIFT = -0.04


def _run(args: tuple) -> tuple[str, object]:
    label, tickers, cache, draws, horizons, kwargs = args
    from nd_geometry.backtest import backtest_basket

    res = backtest_basket(
        tickers,
        range_width=RANGE_WIDTH,
        horizons=tuple(horizons),
        draws=draws,
        fetch=_offline_fetch,
        cache_dir=cache,
        **kwargs,
    )
    return label, res


def development_tickers(work: Path, excluded: set[str]) -> list[str]:
    """Cached SEC companies outside the excluded (v1 basket) set, in ascending ticker order."""
    from nd_geometry.filings import SEC_FACTS_URL, SEC_TICKERS_URL, cached_get

    table = json.loads(cached_get(SEC_TICKERS_URL, _offline_fetch, work, 24 * 7))
    out = []
    for row in table.values():
        ticker = row["ticker"].upper()
        if ticker in excluded:
            continue
        url = SEC_FACTS_URL.format(cik=row["cik_str"])
        from hashlib import sha1

        if (work / f"{sha1(url.encode()).hexdigest()}.bin").exists():
            out.append(ticker)
    return sorted(set(out))


def main() -> None:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--cache-dir", type=Path, required=True)
    p.add_argument("--dev", action="store_true")
    p.add_argument("--held-out", type=Path)
    p.add_argument("--workers", type=int, default=4)
    args = p.parse_args()
    if args.dev == (args.held_out is not None):
        p.error("choose exactly one of --dev or --held-out")

    cfg = json.loads(BASKET.read_text())
    horizons, draws = cfg["horizons"], cfg["draws"]
    v1_basket = set(cfg["tickers"])
    work, manifest = _prepare_cache(args.cache_dir)
    t0 = time.time()
    try:
        if args.dev:
            tickers = development_tickers(work, v1_basket)
            out = OUT_DIR / "revenue-v2-dev.json"
            jobs = [
                (
                    "v2",
                    tickers,
                    work,
                    draws,
                    horizons,
                    {
                        "revenue_width": V2_WIDTH,
                        "revenue_shift": 0.0,
                        "revenue_mix": V2_MIX,
                    },
                ),
                (
                    "v1_adopted",
                    tickers,
                    work,
                    draws,
                    horizons,
                    {"revenue_width": V2_WIDTH, "revenue_shift": V1_SHIFT},
                ),
                (
                    "v1_baseline",
                    tickers,
                    work,
                    draws,
                    horizons,
                    {"revenue_width": RANGE_WIDTH, "revenue_shift": 0.0},
                ),
            ]
        else:
            tickers = sorted(
                {
                    t.strip().upper()
                    for t in args.held_out.read_text().split()
                    if t.strip()
                }
            )
            out = OUT_DIR / "revenue-v2-held-out.json"
            if out.exists():
                raise SystemExit(f"{out} exists: the held-out run happens once")
            jobs = [
                (
                    "v2",
                    tickers,
                    work,
                    draws,
                    horizons,
                    {
                        "revenue_width": V2_WIDTH,
                        "revenue_shift": 0.0,
                        "revenue_mix": V2_MIX,
                    },
                ),
                (
                    "v1_baseline",
                    tickers,
                    work,
                    draws,
                    horizons,
                    {"revenue_width": RANGE_WIDTH, "revenue_shift": 0.0},
                ),
            ]
        with ProcessPoolExecutor(max_workers=args.workers) as pool:
            runs = dict(pool.map(_run, jobs))
        result = {
            "issue": 277,
            "protocol": "docs/research/band-coverage-v2-protocol.md",
            "mode": "development" if args.dev else "held_out",
            "companies": tickers,
            "cache_files": len(manifest),
            "cache_sha256": manifest,
            "fixed": {
                "v2_width": V2_WIDTH,
                "v2_mix": list(V2_MIX),
                "v1_shift": V1_SHIFT,
            },
            "results": {label: _summary(run) for label, run in runs.items()},
            "runtime_seconds": round(time.time() - t0, 1),
        }
    finally:
        shutil.rmtree(work, ignore_errors=True)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(result, indent=2, default=str))
    print(f"companies: {len(tickers)} -> {out.name}")
    for label in result["results"]:
        r = result["results"][label]
        print(label, {m: round(r[m]["coverage_80"], 3) for m in METRICS})


if __name__ == "__main__":
    main()
