# ruff: noqa: E501 (docstrings and provenance strings read better unwrapped)
"""Valuation accuracy harness: batch selection, street-data provenance and error metrics.

Research only. Nothing here writes to the platform database or to packages/engine.
Stdlib only. Money-like values are Decimal.

Rules this file follows (CLAUDE.md, docs/spec/data-sources.md):
- A value a source did not return is recorded as ``unavailable`` with a reason. It is never
  filled in, estimated or backfilled.
- Every available value keeps its source, retrieval time and as-of date.
- Only sources listed as permitted in docs/spec/data-sources.md are contacted. The SEC needs
  a contact User-Agent from the environment (``SEC_USER_AGENT``), never from code.

Subcommands:
    build-batch    Fetch the SEC ticker index and company submissions (cached under
                   ``data/valuation-accuracy/raw``, git-ignored) and select the batch.
    street-status  Write the street fields for each batch ticker. Every field is
                   unavailable unless a CSV with full provenance is imported.

    python scripts/research/valuation_accuracy.py build-batch
    python scripts/research/valuation_accuracy.py street-status [--csv PATH]
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import io
import json
import os
import sys
import time
import urllib.request
from collections.abc import Iterable, Mapping, Sequence
from datetime import UTC, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from statistics import median
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
RESEARCH_DIR = ROOT / "docs" / "research" / "valuation-accuracy"
RAW_DIR = ROOT / "data" / "valuation-accuracy" / "raw"

SEED = "valacc-2026-12-22"
BATCH_SIZE = 150
CANDIDATE_POOL = 400
ALLOWED_EXCHANGES = ("NYSE", "Nasdaq")
EXCLUDED_SIC = frozenset({6770})  # blank-check shells: no operating cash flows to value

# SEC major groups (first two digits of the SIC code) mapped to the SIC divisions.
SIC_DIVISIONS: tuple[tuple[int, int, str], ...] = (
    (1, 9, "agriculture"),
    (10, 14, "mining"),
    (15, 17, "construction"),
    (20, 39, "manufacturing"),
    (40, 49, "transport_utilities"),
    (50, 51, "wholesale"),
    (52, 59, "retail"),
    (60, 67, "finance"),
    (70, 89, "services"),
    (91, 99, "public_admin"),
)

STREET_FIELDS = (
    "price_target_consensus",
    "eps_fy1_consensus",
    "revenue_fy1_consensus",
    "analyst_count",
)

NO_STREET_SOURCE = (
    "No free, keyless, terms-permitted source for consensus price targets or estimates. "
    "Yahoo ToS forbid this use (D32 covers prices only); Finnhub and Alpha Vantage need an "
    "API key that is not created without the owner. See docs/spec/data-sources.md."
)


# ---------------------------------------------------------------- pure functions


def sic_division(sic: int | None) -> str:
    """Map a 4-digit SIC code to its SEC division name. Unknown or missing is 'unclassified'."""
    if sic is None or sic < 100:
        return "unclassified"
    major = sic // 100
    for lo, hi, name in SIC_DIVISIONS:
        if lo <= major <= hi:
            return name
    return "unclassified"


def rank_key(seed: str, identifier: str) -> str:
    """Stable pseudo-random order: the same seed and identifier always rank the same way."""
    return hashlib.sha256(f"{seed}:{identifier}".encode()).hexdigest()


def select_batch(
    candidates: Sequence[Mapping[str, Any]], n: int, seed: str
) -> list[dict]:
    """Pick ``n`` candidates, spread evenly across divisions, in hash-rank order.

    Each candidate needs ``cik`` and ``division``. Candidates are ranked by ``rank_key``.
    Divisions are visited in name order, one candidate at a time, so no hand choice is
    involved. A division with too few candidates simply runs out.
    """
    ranked = sorted(candidates, key=lambda c: rank_key(seed, str(c["cik"])))
    by_division: dict[str, list[dict]] = {}
    for cand in ranked:
        by_division.setdefault(cand["division"], []).append(dict(cand))
    chosen: list[dict] = []
    while len(chosen) < n and any(by_division.values()):
        for name in sorted(by_division):
            if by_division[name] and len(chosen) < n:
                chosen.append(by_division[name].pop(0))
    return chosen


def holdout_split(tickers: Iterable[str], seed: str) -> tuple[list[str], list[str]]:
    """Split tickers into (tuning, hold-out) by hash rank. Tuning gets floor(n / 2)."""
    ordered = sorted(tickers, key=lambda t: rank_key(seed + ":holdout", t))
    cut = len(ordered) // 2
    return sorted(ordered[:cut]), sorted(ordered[cut:])


def abs_pct_error(engine: Decimal, street: Decimal) -> Decimal:
    """|engine - street| / street. A street value must be positive."""
    if street <= 0:
        raise ValueError("street value must be positive")
    return abs(engine - street) / street


def median_abs_pct_error(
    pairs: Iterable[tuple[Decimal | None, Decimal | None]],
) -> Decimal | None:
    """Median absolute % error over pairs. Pairs with a missing side are skipped.

    Returns None when no pair is usable, so the result is never a made-up zero.
    """
    errors = [
        abs_pct_error(engine, street)
        for engine, street in pairs
        if engine is not None and street is not None and street > 0
    ]
    if not errors:
        return None
    return Decimal(median(errors))


def choose_assumption_set(scores: Mapping[str, Decimal | None]) -> str | None:
    """The assumption set with the lowest tuning-split error. Ties go to the name order.

    Sets with no score (None) cannot win. Returns None when no set has a score.
    """
    usable = [(score, name) for name, score in scores.items() if score is not None]
    if not usable:
        return None
    return min(usable)[1]


def evaluate_holdout(
    chosen: str | None,
    baseline: str,
    holdout_pairs: Mapping[str, Sequence[tuple[Decimal | None, Decimal | None]]],
) -> dict[str, Any]:
    """Hold-out error of the chosen set against the baseline set, with the usable count."""
    result: dict[str, Any] = {"chosen": chosen, "baseline": baseline}
    for label, name in (("chosen", chosen), ("baseline", baseline)):
        pairs = holdout_pairs.get(name, ()) if name else ()
        usable = sum(1 for e, s in pairs if e is not None and s is not None and s > 0)
        result[f"{label}_holdout_median_abs_pct_error"] = (
            None if name is None else _to_str(median_abs_pct_error(pairs))
        )
        result[f"{label}_holdout_n"] = usable
    return result


def make_field(
    value: Any,
    *,
    source: str | None,
    retrieved_at: str | None,
    as_of: str | None,
    unavailable_reason: str | None,
) -> dict[str, Any]:
    """One stored field with provenance. ``None`` value becomes an explicit unavailable record."""
    if value is None:
        if not unavailable_reason:
            raise ValueError("an unavailable field needs a reason")
        return {"status": "unavailable", "reason": unavailable_reason}
    if not (source and retrieved_at and as_of):
        raise ValueError("an available field needs source, retrieved_at and as_of")
    return {
        "status": "available",
        "value": _to_str(value),
        "source": source,
        "retrieved_at": retrieved_at,
        "as_of": as_of,
    }


def parse_street_csv(text: str) -> dict[str, dict[str, dict[str, Any]]]:
    """Parse an imported street CSV into provenance fields, keyed by ticker then field.

    Columns: ticker, source, retrieved_at, as_of, then any of STREET_FIELDS. A blank field
    is recorded as unavailable (reason: blank in import). Rows without source,
    retrieved_at or as_of are rejected, because such values could not be traced.
    """
    reader = csv.DictReader(io.StringIO(text))
    required = {"ticker", "source", "retrieved_at", "as_of"}
    if reader.fieldnames is None or not required.issubset(reader.fieldnames):
        raise ValueError(f"street CSV needs columns {sorted(required)}")
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for row in reader:
        ticker = (row.get("ticker") or "").strip().upper()
        if not ticker:
            raise ValueError("street CSV row without a ticker")
        fields: dict[str, dict[str, Any]] = {}
        for field in STREET_FIELDS:
            raw = (row.get(field) or "").strip()
            if raw == "":
                fields[field] = make_field(
                    None,
                    source=None,
                    retrieved_at=None,
                    as_of=None,
                    unavailable_reason="blank in import",
                )
                continue
            fields[field] = make_field(
                _parse_number(raw, field),
                source=row["source"].strip(),
                retrieved_at=row["retrieved_at"].strip(),
                as_of=row["as_of"].strip(),
                unavailable_reason=None,
            )
        out[ticker] = fields
    return out


def _parse_number(raw: str, field: str) -> Decimal:
    try:
        value = Decimal(raw)
    except InvalidOperation as exc:
        raise ValueError(f"{field}: not a number: {raw!r}") from exc
    if field == "analyst_count" and (value < 0 or value != value.to_integral_value()):
        raise ValueError("analyst_count must be a non-negative whole number")
    return value


def _to_str(value: Any) -> str | None:
    return None if value is None else str(value)


# ---------------------------------------------------------------- network (build-batch only)


def _fetch_json(url: str, user_agent: str, cache_path: Path) -> dict[str, Any]:
    """GET a JSON document, using the raw cache when present. Sleeps to stay under the SEC
    fair-access limit (10 requests per second)."""
    if cache_path.exists():
        return json.loads(cache_path.read_text())
    time.sleep(0.12)
    request = urllib.request.Request(url, headers={"User-Agent": user_agent})
    with urllib.request.urlopen(request, timeout=30) as resp:  # noqa: S310 - fixed https host
        body = resp.read()
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    cache_path.write_bytes(body)
    return json.loads(body)


def _user_agent() -> str:
    agent = os.environ.get("SEC_USER_AGENT", "").strip()
    if not agent:
        raise SystemExit(
            "SEC_USER_AGENT is not set. Set it in the environment, never in code."
        )
    return agent


def build_batch() -> dict[str, Any]:
    agent = _user_agent()
    retrieved = datetime.now(UTC).isoformat(timespec="seconds")
    index = _fetch_json(
        "https://www.sec.gov/files/company_tickers_exchange.json",
        agent,
        RAW_DIR / "company_tickers_exchange.json",
    )
    fields = index["fields"]
    rows = [dict(zip(fields, row, strict=True)) for row in index["data"]]
    listed = [r for r in rows if r["exchange"] in ALLOWED_EXCHANGES and r["ticker"]]
    pool = sorted(listed, key=lambda r: rank_key(SEED, str(r["cik"])))[:CANDIDATE_POOL]

    candidates: list[dict[str, Any]] = []
    failures: list[dict[str, str]] = []
    for row in pool:
        cik = str(row["cik"]).zfill(10)
        try:
            sub = _fetch_json(
                f"https://data.sec.gov/submissions/CIK{cik}.json",
                agent,
                RAW_DIR / "submissions" / f"CIK{cik}.json",
            )
        except Exception as exc:  # network or parse failure: recorded, never guessed
            failures.append({"ticker": row["ticker"], "error": type(exc).__name__})
            continue
        sic_raw = sub.get("sic")
        sic = int(sic_raw) if sic_raw not in (None, "") else None
        if sic in EXCLUDED_SIC:
            continue
        candidates.append(
            {
                "cik": cik,
                "ticker": row["ticker"],
                "name": row["name"],
                "exchange": row["exchange"],
                "sic": sic,
                "sic_description": sub.get("sicDescription") or None,
                "division": sic_division(sic),
            }
        )

    batch = select_batch(candidates, BATCH_SIZE, SEED)
    tuning, holdout = holdout_split((b["ticker"] for b in batch), SEED)
    holdout_set = set(holdout)
    for member in batch:
        member["split"] = "holdout" if member["ticker"] in holdout_set else "tuning"
    return {
        "seed": SEED,
        "rule": (
            "Pool: SEC company_tickers_exchange listings on NYSE or Nasdaq, ranked by "
            f"sha256(seed:cik) and cut to the first {CANDIDATE_POOL}. Blank-check SIC 6770 "
            "removed. Batch: round-robin over SIC divisions (name order), each division "
            "taken in hash-rank order, until the batch size is reached. Split: sha256 "
            "rank of tickers, first floor(n/2) tuning, rest hold-out."
        ),
        "batch_size": len(batch),
        "pool_size": len(pool),
        "candidates_after_filters": len(candidates),
        "retrieved_at": retrieved,
        "source": "SEC EDGAR company_tickers_exchange and submissions (free, public domain)",
        "not_stratified": "market capitalisation and geography: no free terms-permitted "
        "source gives market caps; the batch is US-listed SEC filers only",
        "submission_failures": failures,
        "tuning_count": len(tuning),
        "holdout_count": len(holdout),
        "members": batch,
    }


# ---------------------------------------------------------------- street status


def street_status(batch: dict[str, Any], csv_text: str | None) -> dict[str, Any]:
    imported = parse_street_csv(csv_text) if csv_text else {}
    rows = []
    for member in batch["members"]:
        ticker = member["ticker"]
        fields: dict[str, Any] = {}
        supplied = imported.get(ticker, {})
        for field in STREET_FIELDS:
            fields[field] = supplied.get(field) or make_field(
                None,
                source=None,
                retrieved_at=None,
                as_of=None,
                unavailable_reason=NO_STREET_SOURCE
                if not imported
                else "not in import",
            )
        rows.append({"ticker": ticker, "split": member["split"], "street": fields})
    available = sum(
        1
        for row in rows
        for field in STREET_FIELDS
        if row["street"][field]["status"] == "available"
    )
    return {
        "batch_seed": batch["seed"],
        "generated_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "tickers": len(rows),
        "available_fields": available,
        "rows": rows,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    sub.add_parser("build-batch")
    status = sub.add_parser("street-status")
    status.add_argument("--csv", type=Path, default=None, help="imported street CSV")
    args = parser.parse_args(argv)

    batch_path = RESEARCH_DIR / "batch.json"
    if args.cmd == "build-batch":
        batch = build_batch()
        RESEARCH_DIR.mkdir(parents=True, exist_ok=True)
        batch_path.write_text(json.dumps(batch, indent=2) + "\n")
        print(f"wrote {batch_path} with {batch['batch_size']} tickers")
        return 0
    batch = json.loads(batch_path.read_text())
    csv_text = args.csv.read_text() if args.csv else None
    result = street_status(batch, csv_text)
    out = RESEARCH_DIR / "street_status.json"
    out.write_text(json.dumps(result, indent=2) + "\n")
    print(f"wrote {out}: {result['available_fields']} available fields")
    return 0


if __name__ == "__main__":
    sys.exit(main())
