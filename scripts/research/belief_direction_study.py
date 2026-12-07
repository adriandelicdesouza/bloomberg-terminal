"""Belief direction count and hull-volume stability study (issue #66, carried from OPM #41).

Question: the output hull is built from support points found along `directions` search
directions (support.py). Does the hull volume, and the output bounds, depend on how many
directions are used, and how stable is it across seeds?

Two model variants, both valued through erp_engine (EngineValuator, trace=False):
  - base:     10 inputs (corner-hull range, the belief density uses corners)
  - wacc_build: 14 inputs (the belief density switches to the support hull; directions matter)

Volume is reported two ways: `volume_raw` (the hull in output units, $/share, %, x EBITDA, so it
mixes units and is not a meaningful size) and `volume_norm` (outputs divided by a fixed per-model
scale, the span of the largest hull in the study, so it is dimensionless and comparable across
direction counts).

Usage (repo root, shared venv, worktree sources first on the path):
    PYTHONPATH=$PWD/packages/data/src:$PWD/packages/engine/src:$PWD/packages/options/src:\
$PWD/packages/geometry/src:$PWD/packages/portfolio/src:$PWD/packages/geo/src:$PWD/packages/forex/src:$PWD \
    ~/bloomberg-terminal/.venv/bin/python scripts/research/belief_direction_study.py \
    [--quick] [--out docs/research/belief-direction-count.json]

--quick runs a reduced grid for a smoke test. The full run takes roughly 10 to 15 minutes.
The company is an offline synthetic stub (the same driver ranges as tests/nd_fixtures.py), so no
network access and no secrets are involved.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path

import numpy as np
from scipy.spatial import ConvexHull

from nd_geometry.dcf import company_model
from nd_geometry.density import belief_density
from nd_geometry.filings import CompanyInputs, DriverSpec
from nd_geometry.support import support_polytope


def company_stub() -> CompanyInputs:
    """Offline company with explicit driver ranges (mirrors tests/nd_fixtures.py)."""
    drivers = {
        "revenue_growth": DriverSpec("revenue_growth", 0.02, 0.06, 0.10, "default"),
        "growth_fade_to": DriverSpec("growth_fade_to", 0.0, 0.03, 0.06, "default"),
        "ebit_margin": DriverSpec("ebit_margin", 0.10, 0.20, 0.30, "default"),
        "tax_rate": DriverSpec("tax_rate", 0.20, 0.25, 0.30, "default"),
        "capex_pct": DriverSpec("capex_pct", 0.03, 0.05, 0.07, "default"),
        "da_pct": DriverSpec("da_pct", 0.03, 0.045, 0.06, "default"),
        "nwc_pct": DriverSpec("nwc_pct", 0.05, 0.10, 0.15, "default"),
        "other_reinvest_pct": DriverSpec(
            "other_reinvest_pct", 0.0, 0.0, 0.03, "default"
        ),
        "wacc": DriverSpec("wacc", 0.08, 0.10, 0.12, "default"),
        "terminal_growth": DriverSpec("terminal_growth", 0.01, 0.02, 0.03, "default"),
    }
    return CompanyInputs(
        ticker="STUB",
        name="Stub Co",
        cik=0,
        as_of=None,
        fiscal_year_end=None,
        base_revenue=1000.0,
        shares=100.0,
        net_debt=0.0,
        drivers=drivers,
    )


def build_model(variant: str):
    if variant == "base":
        model, _ = company_model(company_stub())
    elif variant == "wacc_build":
        model, _ = company_model(company_stub(), wacc_build=True)
    else:
        raise ValueError(variant)
    return model


def hull_volume(points: np.ndarray, scale: np.ndarray) -> float:
    return float(ConvexHull(points / scale).volume)


def run_support(model, directions: int, seed: int) -> dict:
    t0 = time.perf_counter()
    result = support_polytope(model, directions=directions, seed=seed)
    polytope = result.polytope()
    seconds = time.perf_counter() - t0
    return {
        "directions": directions,
        "seed": seed,
        "seconds": round(seconds, 3),
        "evaluations": result.evaluations,
        "infeasible": result.infeasible,
        "vertices": int(len(polytope.vertices)),
        "facets": int(len(polytope.equations)),
        "volume_raw": float(polytope.volume),
        "bounds": {
            name: [float(lo), float(hi)]
            for name, (lo, hi) in zip(
                model.output_names, polytope.bounds(), strict=True
            )
        },
        "vertex_points": polytope.vertices.tolist(),
    }


def run_belief(model, directions: int, seed: int, draws: int) -> dict:
    """The feasible hull the belief density actually uses (corners when n <= 12, else support)."""
    t0 = time.perf_counter()
    density = belief_density(model, draws=draws, seed=seed, directions=directions)
    seconds = time.perf_counter() - t0
    polytope = density.feasible
    return {
        "directions": directions,
        "seed": seed,
        "seconds": round(seconds, 3),
        "volume_raw": float(polytope.volume),
        "vertices": int(len(polytope.vertices)),
        "bounds": {
            name: [float(lo), float(hi)]
            for name, (lo, hi) in zip(
                model.output_names, polytope.bounds(), strict=True
            )
        },
    }


def summarise(runs: list[dict], scale: np.ndarray) -> dict:
    """Per direction count: mean, sd and coefficient of variation of the normalised volume across
    seeds, and the bias against the largest direction count in the study."""
    by_d: dict[int, list[dict]] = {}
    for r in runs:
        by_d.setdefault(r["directions"], []).append(r)
    reference_d = max(by_d)
    ref = np.mean([r["volume_norm"] for r in by_d[reference_d]])
    table = {}
    for d in sorted(by_d):
        vols = np.array([r["volume_norm"] for r in by_d[d]])
        table[str(d)] = {
            "seeds": len(vols),
            "volume_norm_mean": float(vols.mean()),
            "volume_norm_sd": float(vols.std(ddof=1)) if len(vols) > 1 else 0.0,
            "volume_norm_cv": float(vols.std(ddof=1) / vols.mean())
            if len(vols) > 1
            else 0.0,
            "bias_vs_reference": float(vols.mean() / ref - 1.0),
            "vertices_mean": float(np.mean([r["vertices"] for r in by_d[d]])),
            "seconds_mean": float(np.mean([r["seconds"] for r in by_d[d]])),
        }
    return {
        "reference_directions": reference_d,
        "scale": scale.tolist(),
        "by_directions": table,
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--out", default="docs/research/belief-direction-count.json")
    args = ap.parse_args()

    # (directions, seeds) per variant. Large direction counts get fewer seeds to fit the runtime cap.
    if args.quick:
        grid = {"base": [(50, (0, 1)), (100, (0, 1))], "wacc_build": [(100, (0,))]}
        belief_draws = 500
    else:
        grid = {
            "base": [
                (50, (0, 1, 2, 3, 4)),
                (100, (0, 1, 2, 3, 4)),
                (200, (0, 1, 2, 3, 4)),
                (300, (0, 1, 2, 3, 4)),
                (500, (0, 1)),
                (1000, (0, 1)),
            ],
            "wacc_build": [(50, (0, 1)), (100, (0, 1)), (200, (0, 1))],
        }
        belief_draws = 2000

    out: dict = {
        "issue": 66,
        "carried_from": "options-pricing-model #41",
        "engine": "erp_engine via EngineValuator (trace=False)",
        "grid": {
            k: [{"directions": d, "seeds": list(s)} for d, s in v]
            for k, v in grid.items()
        },
        "belief_draws": belief_draws,
        "variants": {},
    }
    for variant, plan in grid.items():
        model = build_model(variant)
        support_runs = [run_support(model, d, s) for d, seeds in plan for s in seeds]
        # Fixed normalisation: the largest per-output span across this variant's hulls.
        spans = np.array(
            [[hi - lo for lo, hi in r["bounds"].values()] for r in support_runs]
        ).max(axis=0)
        scale = np.where(spans > 0, spans, 1.0)
        for r in support_runs:
            r["volume_norm"] = hull_volume(np.array(r["vertex_points"]), scale)
        belief_runs = [run_belief(model, d, 0, belief_draws) for d, _ in plan]
        for r in belief_runs:
            # A linear rescale by diag(scale) multiplies hull volume by prod(scale).
            r["volume_norm"] = r["volume_raw"] / float(np.prod(scale))
        out["variants"][variant] = {
            "inputs": len(model.inputs),
            "outputs": list(model.output_names),
            "support_hull": summarise(support_runs, scale),
            "belief_hull_seed0": [
                {k: v for k, v in r.items() if k != "vertex_points"}
                for r in belief_runs
            ],
            "support_runs": [
                {k: v for k, v in r.items() if k != "vertex_points"}
                for r in support_runs
            ],
        }
        print(
            f"{variant}: {len(model.inputs)} inputs, {len(support_runs)} support runs",
            flush=True,
        )
        for d, row in out["variants"][variant]["support_hull"]["by_directions"].items():
            print(
                f"  D={d:>5} cv={row['volume_norm_cv']:.4f} bias={row['bias_vs_reference']:+.4f} "
                f"vertices={row['vertices_mean']:.1f} s={row['seconds_mean']:.1f}",
                flush=True,
            )

    path = Path(args.out)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=2) + "\n")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
