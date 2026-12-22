"""Neutral report model shared by the XLSX and PDF writers.

``build_report`` takes the VAL ``latest`` body (or an unavailable reason) and the stored
``val.runs`` inputs. Numbers are kept as the engine's decimal strings and marked ``Num``
so the XLSX writer stores them as numbers.
"""

from __future__ import annotations

import datetime as dt
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation

DISCLAIMER = (
    "Estimates from erp_engine on stored SEC facts and stored market data. "
    "Not investment advice. Unavailable data is shown as Unavailable."
)
UNIT = {"price": "USD", "pct": "%", "pctChg": "%", "range": ""}


@dataclass(frozen=True)
class Num:
    """A decimal string from the engine, written as a number in XLSX."""

    text: str


@dataclass(frozen=True)
class Head:
    """A bold heading cell or header row cell."""

    text: str


Cell = str | Num | Head


@dataclass
class Sheet:
    name: str
    rows: list[list[Cell]] = field(default_factory=list)


@dataclass
class Report:
    symbol: str
    sheets: list[Sheet]


def _is_decimal(text: str) -> bool:
    try:
        Decimal(text)
    except (InvalidOperation, TypeError):
        return False
    return True


def _val_cell(v: dict | None) -> Cell:
    if not v:
        return "Unavailable"
    if v.get("status") == "ok" and v.get("value") is not None:
        value = str(v["value"])
        return Num(value) if _is_decimal(value) else value
    return f"Unavailable: {v.get('reason') or 'no value'}"


def _summary(
    symbol: str,
    name: str,
    generated_at: str,
    body: dict | None,
    run: dict | None,
    reason: str | None,
) -> Sheet:
    s = Sheet("Summary")
    s.rows.append([Head("Valuation report"), ""])
    s.rows.append(["Ticker", symbol])
    s.rows.append(["Company", name])
    s.rows.append(["Currency", "USD"])
    s.rows.append(["Generated (UTC, retrieval time)", generated_at])
    s.rows.append(["Engine", "erp_engine (the single valuation engine)"])
    if body is None or run is None:
        s.rows.append(["Status", "Unavailable"])
        s.rows.append(["Reason", reason or "no valuation available"])
    else:
        s.rows.append(["Status", "ok"])
        s.rows.append(["Valuation run as of", body.get("as_of") or ""])
        s.rows.append(["Engine version", body.get("engine_version") or ""])
        s.rows.append(["Run id", str(body.get("run_id") or "")])
        s.rows.append(["Input hash", run.get("input_hash") or ""])
        s.rows.append(
            ["Fair value per share (USD)", _num_or_text(run.get("per_share"))]
        )
        s.rows.append(
            ["Enterprise value (USD)", _num_or_text(run.get("enterprise_value"))]
        )
        s.rows.append(["Equity value (USD)", _num_or_text(run.get("equity_value"))])
    s.rows.append([])
    s.rows.append([Head("Disclaimer"), DISCLAIMER])
    return s


def _num_or_text(value) -> Cell:
    if value is None or value == "":
        return "Unavailable"
    text = str(value)
    return Num(text) if _is_decimal(text) else text


def _fair_value(body: dict) -> Sheet:
    s = Sheet("Fair value")
    s.rows.append(
        [
            Head(h)
            for h in (
                "Field",
                "Unit",
                "Prior run",
                "Current",
                "Change",
                "Source",
                "As of",
            )
        ]
    )
    for r in body.get("rows", []):
        s.rows.append(
            [
                r.get("label", ""),
                UNIT.get(r.get("format", ""), ""),
                _val_cell(r.get("prior")),
                _val_cell(r.get("current")),
                _val_cell(r.get("change")),
                r.get("source") or "",
                r.get("as_of") or "",
            ]
        )
    return s


def _inputs(run: dict) -> Sheet:
    s = Sheet("Inputs")
    s.rows.append([Head(h) for h in ("Input", "Value", "Source", "As of", "Rule")])
    assumptions = (run.get("inputs") or {}).get("assumptions", {})
    for key, value in assumptions.items():
        s.rows.append(
            [
                key,
                _num_or_text(value) if value is not None else "Unavailable",
                "stored run",
                run.get("run_ts") or "",
                "",
            ]
        )
    for note in (run.get("inputs") or {}).get("notes", []):
        s.rows.append(
            [
                note.get("label", note.get("key", "")),
                _num_or_text(note.get("value")),
                note.get("source", ""),
                note.get("as_of", ""),
                note.get("rule", ""),
            ]
        )
    return s


def _engine(run: dict) -> Sheet:
    s = Sheet("Engine")
    s.rows.append([Head("Item"), Head("Value")])
    s.rows.append(["Output hash", run.get("output_hash") or ""])
    s.rows.append(["Trigger", run.get("trigger") or ""])
    inputs = run.get("inputs") or {}
    s.rows.append(["Accessions", ", ".join(inputs.get("accessions") or [])])
    s.rows.append(["Flags", ", ".join(inputs.get("flags") or [])])
    for module, version in (run.get("module_versions") or {}).items():
        s.rows.append([f"Module {module}", str(version)])
    return s


def build_report(
    symbol: str,
    name: str,
    generated_at: dt.datetime | str,
    body: dict | None,
    run: dict | None,
    reason: str | None = None,
) -> Report:
    """``body`` is the VAL ``latest`` value; ``run`` holds the stored run."""
    gen = (
        generated_at.isoformat()
        if isinstance(generated_at, dt.datetime)
        else generated_at
    )
    sheets = [_summary(symbol, name, gen, body, run, reason)]
    if body is not None and run is not None:
        sheets.append(_fair_value(body))
        sheets.append(_inputs(run))
        sheets.append(_engine(run))
    return Report(symbol=symbol, sheets=sheets)
