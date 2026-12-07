"""Append-only ledger. A run's config must be frozen before scoring; a scored block is spent."""

from __future__ import annotations

import datetime as dt
import hashlib
import json
from pathlib import Path

from forex.paths import LEDGER_PATH as DEFAULT


class LedgerError(Exception):
    pass


def config_hash(cfg: dict) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True).encode()).hexdigest()[:16]


def _read(path: Path) -> list[dict]:
    if not path.exists():
        return []
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def _append(path: Path, rec: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a") as f:
        f.write(json.dumps(rec) + "\n")


def freeze(cfg: dict, path: Path = DEFAULT) -> str:
    h = config_hash(cfg)
    if not any(r["type"] == "freeze" and r["hash"] == h for r in _read(path)):
        _append(
            path,
            {
                "type": "freeze",
                "stage": cfg["name"],
                "hash": h,
                "config": cfg,
                "at": dt.datetime.now(dt.UTC).isoformat(),
            },
        )
    return h


def assert_can_score(cfg: dict, run: int, path: Path = DEFAULT) -> None:
    recs, h = _read(path), config_hash(cfg)
    if not any(r["type"] == "freeze" and r["hash"] == h for r in recs):
        raise LedgerError(
            "config is not frozen (run freeze first, and do not change it afterwards)"
        )
    if any(
        r["type"] == "score" and r["stage"] == cfg["name"] and r["run"] == run
        for r in recs
    ):
        raise LedgerError(
            f"run {run} of stage {cfg['name']} already scored: block is spent"
        )


def record_score(
    cfg: dict, result: dict, path: Path = DEFAULT, data_hash: str | None = None
) -> None:
    assert_can_score(cfg, result["run"], path)
    _append(
        path,
        {
            "type": "score",
            "stage": cfg["name"],
            "hash": config_hash(cfg),
            "run": result["run"],
            "data_hash": data_hash,
            "result": result,
            "at": dt.datetime.now(dt.UTC).isoformat(),
        },
    )


def scores(stage: str, path: Path = DEFAULT) -> list[dict]:
    return [r for r in _read(path) if r["type"] == "score" and r["stage"] == stage]
