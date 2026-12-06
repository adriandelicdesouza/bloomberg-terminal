"""Run the pre-registered width calibration (docs/CALIBRATION_PROTOCOL.md).

Needs the SEC contact in the environment, as the SEC requires:
    ND_SEC_USER_AGENT='Your Name you@example.com' python scripts/calibrate_belief_width.py
Writes docs/calibration/results.json. Run it once per basket revision.
"""

import json
from pathlib import Path

from nd_geometry.backtest import backtest_basket
from nd_geometry.calibration import choose_width, company_bootstrap_coverage, split
from nd_geometry.filings import http_get

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / "data" / "raw" / "sec"


def main() -> None:
    cfg = json.loads((ROOT / "config" / "calibration_basket.json").read_text())
    dev, held = split(cfg["tickers"])
    kw = dict(horizons=tuple(cfg["horizons"]), draws=cfg["draws"], fetch=http_get, cache_dir=CACHE)
    sweep, dev_results = [], {}
    for w in cfg["widths"]:
        res = backtest_basket(dev, range_width=w, **kw)
        dev_results[w] = res
        sweep.append((w, res.coverage(0.8)))
    choice = choose_width(sweep, cfg["target_coverage"])
    held_res = backtest_basket(held, range_width=choice.width, **kw)
    cov, lo, hi = company_bootstrap_coverage(held_res, 0.8)
    out = {
        "development": dev,
        "held_out": held,
        "development_sweep": [{"width": w, "coverage_80": c} for w, c in sweep],
        "chosen_width": choice.width,
        "target_met_on_development": choice.target_met,
        "held_out_coverage_80": cov,
        "held_out_ci95": [lo, hi],
        "held_out_forecasts": len(held_res.rows),
        "held_out_skipped": held_res.skipped,
    }
    target = ROOT / "docs" / "calibration" / "results.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(out, indent=2))
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
