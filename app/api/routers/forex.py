"""FX research read routes (#217). Read-only (D11): no route writes anything.

- ``/api/fx/ledger``: the append-only research ledger (``ledger/runs.jsonl``
  of the forex research suite). Freeze and score records; a score is not
  re-derived here, only displayed.
- ``/api/fx/status``: coverage of the monthly 15m Parquet store.
- ``/api/fx/candles``: resampled bars with EMA and SMA computed server side.

The ledger lives in ``packages/forex/ledger``; the 15m Parquet store is read from
``legacy/forex-research/data/m15``. Paths can be overridden with
``FX_LEDGER_PATH`` and ``FX_DATA_DIR``. A missing store is ``unavailable``.
"""

from __future__ import annotations

import json
import math
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Literal

from fastapi import APIRouter, Query
from pydantic import BaseModel

from app.api.routers.sec import miss, ok

router = APIRouter(prefix="/api/fx", tags=["fx"])

REPO_ROOT = Path(__file__).resolve().parents[3]
DEFAULT_LEDGER = REPO_ROOT / "packages" / "forex" / "ledger" / "runs.jsonl"
DEFAULT_DATA = REPO_ROOT / "legacy" / "forex-research" / "data" / "m15"
SOURCE = "forex research store (Dukascopy 1m -> 15m)"
PAIR_STORED = "EURUSD"
RANGE_BARS = {"1D": 96, "1W": 672, "1M": 2880, "3M": 8640, "1Y": 35040, "ALL": None}
BAR_MINUTES = {"15m": 15, "1H": 60, "4H": 240, "1D": 1440}


def _ledger_path() -> Path:
    import os

    return Path(os.environ.get("FX_LEDGER_PATH") or DEFAULT_LEDGER)


def _data_dir() -> Path:
    import os

    return Path(os.environ.get("FX_DATA_DIR") or DEFAULT_DATA)


def _dec(value: Any) -> str | None:
    """A float or string from the research record as a Decimal string."""
    if value is None:
        return None
    try:
        d = Decimal(repr(value)) if isinstance(value, float) else Decimal(str(value))
    except InvalidOperation:
        return None
    return format(d, "f")


def _diff(a: Any, b: Any) -> str | None:
    if a is None or b is None:
        return None
    return format(Decimal(repr(float(a))) - Decimal(repr(float(b))), "f")


# ------------------------------------------------------------------ ledger
class Ledger(BaseModel):
    status: str
    reason: str | None = None
    rows: list[dict[str, Any]]
    as_of: str | None


def _ledger_rows(records: list[dict]) -> list[dict]:
    rows: list[dict] = []
    for rec in records:
        at = rec.get("at")
        stage = rec.get("stage", "")
        if rec.get("type") == "freeze":
            run_id = f"{stage}#{rec.get('hash', '')}"
            rows.append(
                {
                    "run_id": ok(run_id, "ledger", at),
                    "stage": ok(stage, "ledger", at),
                    "test_block": miss("not scored yet", "ledger", at),
                    "logloss_vs_base": miss("not scored yet", "ledger", at),
                    "brier_vs_base": miss("not scored yet", "ledger", at),
                    "status": ok("frozen", "ledger", at),
                    "recorded_at": ok(at or "", "ledger", at),
                }
            )
        elif rec.get("type") == "score":
            result = rec.get("result") or {}
            run = rec.get("run", result.get("run"))
            horizons = result.get("horizons") or {}
            # Comparison is taken at the shortest horizon in the record (15m).
            h = horizons.get("15m") or next(iter(horizons.values()), None)
            direction = (h or {}).get("direction", {})
            ll = _diff(direction.get("logloss_model"), direction.get("logloss_base"))
            br = _diff(direction.get("brier_model"), direction.get("brier_base"))
            test = result.get("test")
            rows.append(
                {
                    "run_id": ok(f"{stage}-{run}", "ledger", at),
                    "stage": ok(stage, "ledger", at),
                    "test_block": ok(" to ".join(test), "ledger", at)
                    if test
                    else miss("test block not recorded", "ledger", at),
                    "logloss_vs_base": ok(ll, "ledger", at)
                    if ll is not None
                    else miss("no direction metrics", "ledger", at),
                    "brier_vs_base": ok(br, "ledger", at)
                    if br is not None
                    else miss("no direction metrics", "ledger", at),
                    "status": ok("scored", "ledger", at),
                    "recorded_at": ok(at or "", "ledger", at),
                }
            )
    return rows


@router.get("/ledger", response_model=Ledger)
def ledger() -> dict:
    path = _ledger_path()
    if not path.exists():
        return {
            "status": "unavailable",
            "reason": "research ledger file not found",
            "rows": [],
            "as_of": None,
        }
    records = []
    for line in path.read_text().splitlines():
        if line.strip():
            records.append(json.loads(line))
    as_of = records[-1].get("at") if records else None
    return {"status": "ok", "rows": _ledger_rows(records), "as_of": as_of}


# ------------------------------------------------------------ diagnostics
BAR_RUNS = 14  # pre-registered bar: beat both baselines in 14 of 20 scored runs
BAR_OF = 20
SCORED_FROM_RUN = 2  # run 1 is warm-up (forex.research.summary)


class Diagnostics(BaseModel):
    status: str
    reason: str | None = None
    bar: dict[str, int]
    stages: list[dict[str, Any]]
    as_of: str | None


def _read_records(path: Path) -> list[dict]:
    out = []
    for line in path.read_text().splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def _diagnostics(records: list[dict]) -> list[dict]:
    """Stored values only: counts, ECE, bins and regimes are read from score
    records, never recomputed. Anything a record lacks is reported as missing."""
    by_stage: dict[str, list[dict]] = {}
    for rec in records:
        if rec.get("type") == "score":
            by_stage.setdefault(rec.get("stage", ""), []).append(rec)
    stages = []
    for stage, recs in by_stage.items():
        recs = sorted(recs, key=lambda r: (r.get("run") is None, r.get("run") or 0))
        counted = [r for r in recs if (r.get("run") or 0) >= SCORED_FROM_RUN]
        names: list[str] = []
        for r in recs:
            for h in (r.get("result") or {}).get("horizons") or {}:
                if h not in names:
                    names.append(h)
        horizons = []
        for h in names:
            beats = sum(
                bool(
                    ((r.get("result") or {}).get("horizons") or {})
                    .get(h, {})
                    .get("beats_both_baselines")
                )
                for r in counted
            )
            latest = None
            for r in recs:  # latest record that actually scored this horizon
                v = ((r.get("result") or {}).get("horizons") or {}).get(h)
                if v and "skipped" not in v:
                    latest = (r, v)
            row: dict[str, Any] = {
                "horizon": h,
                "beats": beats,
                "scored": len(counted),
                "bar": BAR_RUNS,
                "bar_of": BAR_OF,
                "passes_bar": beats >= BAR_RUNS,
                "run": None,
                "ece": None,
                "reliability": [],
                "regimes": None,
                "missing": {},
            }
            if latest is None:
                row["missing"]["ece"] = row["missing"]["reliability"] = (
                    "horizon not scored"
                )
                row["missing"]["regimes"] = "horizon not scored"
            else:
                r, v = latest
                row["run"] = r.get("run")
                if v.get("ece") is not None:
                    row["ece"] = _dec(v["ece"])
                else:
                    row["missing"]["ece"] = "not recorded for this stage"
                rel = v.get("reliability")
                if rel:
                    row["reliability"] = [
                        {
                            "mean_p": _dec(b["mean_p"]),
                            "freq": _dec(b["freq"]),
                            "n": int(b["n"]),
                        }
                        for b in rel
                    ]
                else:
                    row["missing"]["reliability"] = "not recorded for this stage"
                reg = v.get("regimes")
                if isinstance(reg, dict) and reg:
                    row["regimes"] = reg
                else:
                    row["missing"]["regimes"] = "no causal regime breakdown recorded"
            horizons.append(row)
        stages.append({"stage": stage, "runs": len(recs), "horizons": horizons})
    return stages


@router.get("/diagnostics", response_model=Diagnostics)
def diagnostics() -> dict:
    path = _ledger_path()
    bar = {"beats": BAR_RUNS, "of": BAR_OF}
    if not path.exists():
        return {
            "status": "unavailable",
            "reason": "research ledger file not found",
            "bar": bar,
            "stages": [],
            "as_of": None,
        }
    records = _read_records(path)
    as_of = records[-1].get("at") if records else None
    return {"status": "ok", "bar": bar, "stages": _diagnostics(records), "as_of": as_of}


# ------------------------------------------------------------------ store
def _load_store():
    """(frame, reason): the concatenated 15m store, or None with a reason."""
    try:
        import pandas as pd
    except ImportError:
        return None, "pandas is not installed in the API environment"
    d = _data_dir()
    files = sorted(d.glob("*.parquet")) if d.is_dir() else []
    if not files:
        return None, f"no 15m Parquet store under {d}"
    try:
        frame = pd.concat([pd.read_parquet(f) for f in files]).sort_index()
    except ImportError:
        return None, "no Parquet engine (pyarrow) installed in the API environment"
    frame = frame[~frame.index.duplicated(keep="last")]
    return frame, None


class Status(BaseModel):
    first_bar: dict[str, Any]
    last_bar: dict[str, Any]
    bars: dict[str, Any]
    gaps_repaired: dict[str, Any]
    gaps_open: dict[str, Any]
    last_pull: dict[str, Any]
    next_pull: dict[str, Any]
    source: dict[str, Any]


@router.get("/status", response_model=Status)
def status() -> dict:
    frame, reason = _load_store()
    if frame is None:
        m = miss(reason or "store not available")
        return {
            k: m
            for k in [
                "first_bar",
                "last_bar",
                "bars",
                "gaps_repaired",
                "gaps_open",
                "last_pull",
                "next_pull",
                "source",
            ]
        }
    first, last = frame.index.min().isoformat(), frame.index.max().isoformat()
    unknown = miss("gap accounting is not recorded by the store")
    return {
        "first_bar": ok(first, SOURCE, last),
        "last_bar": ok(last, SOURCE, last),
        "bars": ok(str(len(frame)), SOURCE, last),
        "gaps_repaired": unknown,
        "gaps_open": unknown,
        "last_pull": miss("pull times are not recorded in the store"),
        "next_pull": miss("the pull schedule is not recorded in the repo"),
        "source": ok(SOURCE, SOURCE, last),
    }


# ---------------------------------------------------------------- candles
class Candles(BaseModel):
    status: str
    reason: str | None = None
    bars: list[list[Any]]
    ema: list[list[Any]]
    sma: list[list[Any]]
    source: str | None
    as_of: str | None


def _ema_sma_rows(
    frame, bars_per: str, range_key: str, ema_n: int, sma_n: int, max_points: int
):
    import pandas as pd

    agg = {"open": "first", "high": "max", "low": "min", "close": "last"}
    rule = {"15m": "15min", "1H": "1h", "4H": "4h", "1D": "1D"}[bars_per]
    # Indicators run over the full history so the window starts warm.
    res = (
        frame[list(agg)]
        .resample(rule, label="left", closed="left")
        .agg(agg)
        .dropna(subset=["open"])
    )
    close = res["close"]
    ema = close.ewm(span=ema_n, adjust=False).mean()
    sma = close.rolling(sma_n).mean()
    keep = RANGE_BARS[range_key]
    if keep is not None:
        res, ema, sma = res.iloc[-keep:], ema.iloc[-keep:], sma.iloc[-keep:]
    n = len(res)
    stride = max(1, math.ceil(n / max_points))
    # Stride from the newest bar so the latest bar is always kept.
    idx = list(range(n - 1, -1, -stride))[::-1]

    def t(i) -> str:
        return res.index[i].isoformat()

    bars = [
        [
            t(i),
            format(res["open"].iloc[i], "f"),
            format(res["high"].iloc[i], "f"),
            format(res["low"].iloc[i], "f"),
            format(res["close"].iloc[i], "f"),
        ]
        for i in idx
    ]
    ema_rows = [
        [t(i), repr(float(ema.iloc[i]))] for i in idx if not pd.isna(ema.iloc[i])
    ]
    sma_rows = [
        [t(i), repr(float(sma.iloc[i]))] for i in idx if not pd.isna(sma.iloc[i])
    ]
    return bars, ema_rows, sma_rows, (res.index[-1].isoformat() if n else None)


@router.get("/candles", response_model=Candles)
def candles(
    pair: str = Query("EURUSD", pattern=r"^[A-Z]{6}$"),
    bars: Literal["15m", "1H", "4H", "1D"] = "1H",
    range: Literal["1D", "1W", "1M", "3M", "1Y", "ALL"] = Query("1M", alias="range"),
    ema: int = Query(20, ge=2, le=500),
    sma: int = Query(50, ge=2, le=500),
    max_points: int = Query(5000, ge=10, le=20000),
) -> dict:
    empty = {"bars": [], "ema": [], "sma": [], "source": None, "as_of": None}
    if pair != PAIR_STORED:
        return {
            "status": "unavailable",
            "reason": f"pair {pair} is not in the store",
            **empty,
        }
    frame, reason = _load_store()
    if frame is None:
        return {"status": "unavailable", "reason": reason, **empty}
    try:
        bar_rows, ema_rows, sma_rows, as_of = _ema_sma_rows(
            frame, bars, range, ema, sma, max_points
        )
    except ImportError:
        return {
            "status": "unavailable",
            "reason": "pandas is not installed in the API environment",
            **empty,
        }
    if not bar_rows:
        return {
            "status": "unavailable",
            "reason": "no bars in the requested range",
            **empty,
        }
    return {
        "status": "ok",
        "reason": None,
        "bars": bar_rows,
        "ema": ema_rows,
        "sma": sma_rows,
        "source": SOURCE,
        "as_of": as_of,
    }
