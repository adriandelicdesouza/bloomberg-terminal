#!/usr/bin/env python3
"""Import portfolio v2 JSON and SQLite alerts into Postgres (#113, spec 09 M2).

Dry-run is the default. Nothing is written unless ``--apply`` is given.

Steps (spec 09, data migration):
1. Back up the JSON and the SQLite file to ``--backup-dir`` (apply only).
2. Create ``ref.instruments`` per ticker, with ``yahoo`` identifiers from the
   seed's ``symbols``. Names are not in the source, so the ticker is the name.
3. Insert account ``MAIN`` (USD) and the USD/CAD currency rows.
4. Insert trades. Each trade keeps ``note = "portfolio_v2:<id>"``, which makes
   re-runs idempotent. Trades on non-USD listings are booked at face value as
   USD, the live ledger's treatment of untagged fills (owner decision, 2026-12-07);
   the report lists them in ``usd_treated_trades``. No FX rate is invented.
5. Replay the trades with ``portfolio.ledger`` (average cost, D31). Cross-check
   the average-cost total against the ledger. FIFO realized P&L is computed by
   this script and reported, because the ledger does not use FIFO.
6. ``groups`` are not migrated: ``pf.targets`` needs a ``target_weight``, and the
   source has none.
7. Migrate SQLite ``alerts`` into ``notify.rules`` with ``enabled = false``.
8. Caches and signal JSON are not migrated (spec steps 8 and 9).
9. Validate inside the transaction: per-symbol net quantity in the database
   must equal the net quantity of the imported JSON trades. A mismatch rolls back.
10. Write the reconciliation report to ``logs/`` (apply only).

Source files are only read and copied. They are never deleted or modified.

Usage::

    PF_DATABASE_URL=postgresql+psycopg://... \\
        python app/migrations/data/import_portfolio_v2.py \\
        --json data/portfolio_v2.json --sqlite data/terminal.db   # dry-run
    ... --apply                                               # write
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import sqlite3
import sys
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[3]
if str(ROOT) not in sys.path:  # run as a script: make app/ and packages importable
    sys.path.insert(0, str(ROOT))

from portfolio.ledger import LedgerError, build_ledger  # noqa: E402
from portfolio.ledger import Trade as LedgerTrade  # noqa: E402

NOTE_PREFIX = "portfolio_v2:"
SIDES = {"BUY": "buy", "SELL": "sell"}
CURRENCIES = {"USD": "US Dollar", "CAD": "Canadian Dollar"}
ZERO = Decimal(0)
ONE = Decimal(1)


@dataclass
class Plan:
    account: str
    inception: str | None
    total_json_trades: int = 0
    importable: list[dict[str, Any]] = field(default_factory=list)
    usd_treated: list[dict[str, str]] = field(default_factory=list)
    skipped: list[dict[str, str]] = field(default_factory=list)
    instruments: dict[str, dict[str, Any]] = field(default_factory=dict)
    alerts: list[dict[str, Any]] = field(default_factory=list)
    groups_not_migrated: int = 0
    json_net: dict[str, Decimal] = field(default_factory=dict)
    importable_net: dict[str, Decimal] = field(default_factory=dict)
    realized_avg_cost: dict[str, Decimal] = field(default_factory=dict)
    realized_fifo: dict[str, Decimal] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text())


def load_alerts(path: Path | None) -> list[dict[str, Any]]:
    """Alerts from the SQLite terminal database. A missing file means none."""
    if path is None or not path.exists():
        return []
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    try:
        con.row_factory = sqlite3.Row
        has = con.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='alerts'"
        ).fetchone()
        if not has:
            return []
        return [dict(r) for r in con.execute("SELECT * FROM alerts ORDER BY id")]
    finally:
        con.close()


def _avg_cost_realized(trades: list[dict[str, Any]]) -> dict[str, Decimal]:
    """Realized P&L per ticker under average cost (D31, the ledger method).

    Longs only, as in the seed.
    """
    qty: dict[str, Decimal] = {}
    cost: dict[str, Decimal] = {}
    realized: dict[str, Decimal] = {}
    for t in trades:
        tk, q, p = t["ticker"], t["quantity"], t["price"]
        if t["side"] == "buy":
            qty[tk] = qty.get(tk, ZERO) + q
            cost[tk] = cost.get(tk, ZERO) + q * p
        else:
            held = qty.get(tk, ZERO)
            if held <= 0 or q > held:
                raise ValueError(f"{t['id']}: sell of {q} {tk} exceeds holding {held}")
            avg = cost[tk] / held
            realized[tk] = realized.get(tk, ZERO) + (p - avg) * q
            cost[tk] -= avg * q
            qty[tk] = held - q
    return realized


def _fifo_realized(trades: list[dict[str, Any]]) -> dict[str, Decimal]:
    """Realized P&L per ticker under FIFO tax lots.

    Reported only: the ledger does not use FIFO.
    """
    from collections import deque

    lots: dict[str, deque] = {}
    realized: dict[str, Decimal] = {}
    for t in trades:
        tk, q, p = t["ticker"], t["quantity"], t["price"]
        if t["side"] == "buy":
            lots.setdefault(tk, deque()).append([q, p])
            continue
        remaining = q
        book = lots.get(tk, deque())
        while remaining > 0:
            if not book:
                raise ValueError(f"{t['id']}: sell exceeds lots for {tk}")
            lot = book[0]
            take = min(remaining, lot[0])
            realized[tk] = realized.get(tk, ZERO) + (p - lot[1]) * take
            lot[0] -= take
            remaining -= take
            if lot[0] == 0:
                book.popleft()
    return realized


def build_plan(
    seed: dict[str, Any], alerts: list[dict[str, Any]], account: str = "MAIN"
) -> Plan:
    symbols = seed.get("symbols", {})
    config = seed.get("config", {})
    plan = Plan(account=account, inception=config.get("inception"))
    raw = seed.get("trades", [])
    plan.total_json_trades = len(raw)
    plan.groups_not_migrated = len(seed.get("groups", {}))

    for t in raw:
        tid, ticker = t.get("id", "?"), t.get("ticker", "")
        qty_raw = t.get("quantity")
        try:
            side = SIDES[t["action"]]
            qty = Decimal(str(qty_raw))
            price = Decimal(str(t["fill_price"]))
            trade_date = dt.date.fromisoformat(t["date"])
        except (KeyError, ValueError, ArithmeticError) as exc:
            plan.skipped.append(
                {"id": tid, "ticker": ticker, "reason": f"bad source row: {exc}"}
            )
            continue
        if qty <= 0 or price < 0 or not tid[1:].isdigit():
            plan.skipped.append(
                {"id": tid, "ticker": ticker, "reason": "bad quantity, price or id"}
            )
            continue
        # Owner decision (D48): non-USD listings are booked at face value as USD,
        # the live ledger's treatment of untagged fills (#24). No FX rate is invented.
        ccy = symbols.get(ticker, {}).get("ccy", "USD")
        if ccy != "USD":
            plan.usd_treated.append({"id": tid, "ticker": ticker, "listing_ccy": ccy})
        plan.importable.append(
            {
                "id": tid,
                "ticker": ticker,
                "side": side,
                "quantity": qty,
                "price": price,
                "trade_date": trade_date,
                "ccy": ccy,
            }
        )

    for t in plan.importable:
        sign = ONE if t["side"] == "buy" else -ONE
        plan.importable_net[t["ticker"]] = (
            plan.importable_net.get(t["ticker"], ZERO) + sign * t["quantity"]
        )
    for t in raw:
        try:
            sign = ONE if SIDES[t["action"]] == "buy" else -ONE
            q = Decimal(str(t["quantity"]))
        except (KeyError, ArithmeticError):
            continue
        plan.json_net[t["ticker"]] = plan.json_net.get(t["ticker"], ZERO) + sign * q

    for ticker in sorted({t["ticker"] for t in plan.importable}):
        sym = symbols.get(ticker, {})
        identifiers = []
        if sym.get("yahoo"):
            identifiers.append({"scheme": "yahoo", "value": sym["yahoo"]})
        plan.instruments[ticker] = {"currency": "USD", "identifiers": identifiers}

    ordered = sorted(plan.importable, key=lambda x: (x["trade_date"], int(x["id"][1:])))
    plan.importable = ordered
    try:
        plan.realized_avg_cost = _avg_cost_realized(ordered)
    except ValueError as exc:
        plan.errors.append(str(exc))

    try:
        plan.realized_fifo = _fifo_realized(ordered)
    except ValueError as exc:
        plan.errors.append(str(exc))

    ledger_events = [
        LedgerTrade(
            id=int(t["id"][1:]),
            account=account,
            instrument=t["ticker"],
            side=t["side"],
            quantity=t["quantity"],
            price=t["price"],
            trade_date=t["trade_date"],
            currency="USD",
            fx_to_usd=ONE,
            fees=ZERO,
        )
        for t in ordered
    ]
    try:
        result = build_ledger(ledger_events)
    except LedgerError as exc:
        plan.errors.append(f"ledger replay: {exc}")
    else:
        # The ledger is average cost (D31). Its total must match the script total.
        ledger_total = result.realized_native.get("USD", ZERO)
        script_total = sum(plan.realized_avg_cost.values(), ZERO)
        if abs(ledger_total - script_total) > Decimal("0.000001"):
            plan.errors.append(
                f"average-cost total {script_total} != ledger {ledger_total}"
            )

    for a in alerts:
        plan.alerts.append(
            {
                "source_id": a.get("id"),
                "ticker": a.get("ticker"),
                "condition": a.get("condition"),
                "threshold": a.get("threshold"),
                "was_active": bool(a.get("active")),
            }
        )
    return plan


def backup(paths: list[Path], backup_dir: Path, stamp: str) -> list[Path]:
    """Copy each source with a timestamp and verify sizes. Never removes a source."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for src in paths:
        dst = backup_dir / f"{src.stem}.{stamp}{src.suffix}"
        if dst.exists():
            raise FileExistsError(dst)
        shutil.copy2(src, dst)
        if dst.stat().st_size != src.stat().st_size:
            raise OSError(f"backup size mismatch for {src}")
        out.append(dst)
    return out


def _summary(plan: Plan) -> dict[str, Any]:
    return {
        "json_trades": plan.total_json_trades,
        "importable_trades": len(plan.importable),
        "skipped_trades": plan.skipped,
        "usd_treated_trades": plan.usd_treated,
        "instruments": sorted(plan.instruments),
        "json_net_quantity": {k: str(v) for k, v in sorted(plan.json_net.items())},
        "importable_net_quantity": {
            k: str(v) for k, v in sorted(plan.importable_net.items())
        },
        "realized_pnl_average_cost": {
            k: str(v) for k, v in sorted(plan.realized_avg_cost.items())
        },
        "realized_pnl_fifo": {k: str(v) for k, v in sorted(plan.realized_fifo.items())},
        "realized_total_average_cost": str(sum(plan.realized_avg_cost.values(), ZERO)),
        "realized_total_fifo": str(sum(plan.realized_fifo.values(), ZERO)),
        "lot_method_in_ledger": "average cost (D31); FIFO is reported only",
        "alerts_to_migrate": len(plan.alerts),
        "groups_not_migrated": plan.groups_not_migrated,
        "errors": plan.errors,
    }


def apply_plan(session, plan: Plan) -> dict[str, Any]:
    """Write the plan in one transaction. Idempotent: existing rows are reused."""
    from sqlalchemy import select, text

    from app.api.db.models_pf import Account, Trade
    from app.api.db.models_ref import Currency, Instrument, InstrumentIdentifier

    counts = {
        "currencies": 0,
        "account": 0,
        "instruments": 0,
        "identifiers": 0,
        "trades_inserted": 0,
        "trades_already_present": 0,
        "alerts_inserted": 0,
        "alerts_already_present": 0,
    }
    now = dt.datetime.now(dt.UTC)

    used = {"USD"}
    for code in sorted(used):
        if session.get(Currency, code) is None:
            session.add(
                Currency(
                    code=code,
                    name=CURRENCIES[code],
                    minor_units=2,
                    source="iso4217 static reference",
                    retrieved_at=now,
                )
            )
            counts["currencies"] += 1
    session.flush()

    account = session.scalar(select(Account).where(Account.name == plan.account))
    if account is None:
        account = Account(name=plan.account, base_currency="USD", is_active=True)
        session.add(account)
        session.flush()
        counts["account"] += 1

    instrument_ids: dict[str, int] = {}
    for ticker, info in sorted(plan.instruments.items()):
        inst = session.scalar(
            select(Instrument).where(
                Instrument.display_symbol == ticker, Instrument.kind == "equity"
            )
        )
        if inst is None:
            inst = Instrument(
                kind="equity",
                display_symbol=ticker,
                name=ticker,
                native_currency=info["currency"],
                source="portfolio_v2",
                retrieved_at=now,
            )
            session.add(inst)
            session.flush()
            counts["instruments"] += 1
        instrument_ids[ticker] = inst.id
        for ident in info["identifiers"]:
            valid_from = (
                dt.date.fromisoformat(plan.inception) if plan.inception else now.date()
            )
            exists = session.scalar(
                select(InstrumentIdentifier).where(
                    InstrumentIdentifier.instrument_id == inst.id,
                    InstrumentIdentifier.scheme == ident["scheme"],
                    InstrumentIdentifier.value == ident["value"],
                    InstrumentIdentifier.valid_from == valid_from,
                )
            )
            if exists is None:
                session.add(
                    InstrumentIdentifier(
                        instrument_id=inst.id,
                        scheme=ident["scheme"],
                        value=ident["value"],
                        valid_from=valid_from,
                        source="portfolio_v2",
                        retrieved_at=now,
                    )
                )
                counts["identifiers"] += 1
    session.flush()

    for t in plan.importable:
        note = f"{NOTE_PREFIX}{t['id']}"
        if session.scalar(
            select(Trade.id).where(Trade.account_id == account.id, Trade.note == note)
        ):
            counts["trades_already_present"] += 1
            continue
        session.add(
            Trade(
                account_id=account.id,
                instrument_id=instrument_ids[t["ticker"]],
                side=t["side"],
                quantity=t["quantity"],
                price=t["price"],
                currency="USD",
                fees=ZERO,
                trade_date=t["trade_date"],
                fx_to_usd=None,
                fx_source=None,
                note=note,
            )
        )
        counts["trades_inserted"] += 1
    session.flush()

    for a in plan.alerts:
        condition = {
            "condition": a["condition"],
            "threshold": a["threshold"],
            "source": "terminal.db alerts",
            "source_id": a["source_id"],
        }
        exists = session.execute(
            text(
                "SELECT 1 FROM notify.rules WHERE kind='threshold' AND target=:t "
                "AND condition = CAST(:c AS jsonb)"
            ),
            {"t": a["ticker"], "c": json.dumps(condition, sort_keys=True)},
        ).first()
        if exists:
            counts["alerts_already_present"] += 1
            continue
        session.execute(
            text(
                "INSERT INTO notify.rules "
                "(kind, target, condition, enabled, created_at) "
                "VALUES ('threshold', :t, CAST(:c AS jsonb), false, now())"
            ),
            {"t": a["ticker"], "c": json.dumps(condition, sort_keys=True)},
        )
        counts["alerts_inserted"] += 1
    session.flush()
    return counts


def validate(session, plan: Plan) -> dict[str, Any]:
    """Compare database net quantities with the JSON trades that were imported."""
    from sqlalchemy import func, select

    from app.api.db.models_pf import Account, Trade
    from app.api.db.models_ref import Instrument

    account = session.scalar(select(Account).where(Account.name == plan.account))
    rows = session.execute(
        select(Instrument.display_symbol, Trade.side, func.sum(Trade.quantity))
        .join(Instrument, Instrument.id == Trade.instrument_id)
        .where(Trade.account_id == account.id, Trade.note.like(f"{NOTE_PREFIX}%"))
        .group_by(Instrument.display_symbol, Trade.side)
    ).all()
    net: dict[str, Decimal] = {}
    for symbol, side, qty in rows:
        sign = ONE if side == "buy" else -ONE
        net[symbol] = net.get(symbol, ZERO) + sign * Decimal(qty)
    trade_count = session.scalar(
        select(func.count())
        .select_from(Trade)
        .where(Trade.account_id == account.id, Trade.note.like(f"{NOTE_PREFIX}%"))
    )
    mismatches = []
    for ticker in sorted(set(net) | set(plan.importable_net)):
        if net.get(ticker, ZERO) != plan.importable_net.get(ticker, ZERO):
            mismatches.append(
                {
                    "ticker": ticker,
                    "database": str(net.get(ticker, ZERO)),
                    "json": str(plan.importable_net.get(ticker, ZERO)),
                }
            )
    return {
        "db_portfolio_v2_trades": trade_count,
        "expected_trades": len(plan.importable),
        "net_quantity_mismatches": mismatches,
        "ok": not mismatches and trade_count == len(plan.importable),
    }


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument(
        "--json",
        type=Path,
        default=ROOT / "data" / "portfolio_v2.json",
        help="portfolio v2 JSON (default: data/portfolio_v2.json)",
    )
    p.add_argument(
        "--sqlite",
        type=Path,
        default=ROOT / "data" / "terminal.db",
        help="terminal SQLite file with the alerts table",
    )
    p.add_argument("--account", default="MAIN")
    p.add_argument(
        "--database-url",
        default=os.environ.get("PF_DATABASE_URL"),
        help="Postgres 17 URL (default: PF_DATABASE_URL)",
    )
    p.add_argument("--backup-dir", type=Path, default=ROOT / "data" / "backups")
    p.add_argument("--report-dir", type=Path, default=ROOT / "logs")
    p.add_argument(
        "--apply", action="store_true", help="write to the database (default: dry-run)"
    )
    args = p.parse_args(argv)

    if not args.json.exists():
        print(f"JSON source not found: {args.json}", file=sys.stderr)
        return 2
    seed = load_json(args.json)
    alerts = load_alerts(args.sqlite)
    plan = build_plan(seed, alerts, account=args.account)
    summary = _summary(plan)
    stamp = dt.datetime.now(dt.UTC).strftime("%Y%m%dT%H%M%S%fZ")
    report: dict[str, Any] = {
        "mode": "apply" if args.apply else "dry-run",
        "stamp": stamp,
        "source_json": str(args.json),
        "source_sqlite": str(args.sqlite),
        "plan": summary,
    }

    if plan.errors:
        report["refused"] = "ledger or holding errors in the source; nothing written"
        print(json.dumps(report, indent=2))
        return 1

    if not args.apply:
        if args.database_url:
            from sqlalchemy import create_engine, func, select
            from sqlalchemy.orm import Session

            from app.api.db.models_pf import Account, Trade

            eng = create_engine(args.database_url)
            with Session(eng) as s:
                acct = s.scalar(select(Account).where(Account.name == plan.account))
                existing = 0
                if acct:
                    existing = s.scalar(
                        select(func.count())
                        .select_from(Trade)
                        .where(
                            Trade.account_id == acct.id,
                            Trade.note.like(f"{NOTE_PREFIX}%"),
                        )
                    )
                report["database_check"] = {
                    "account_exists": acct is not None,
                    "portfolio_v2_trades_present": existing,
                    "would_insert_trades": len(plan.importable) - existing,
                }
            eng.dispose()
        else:
            report["database_check"] = "skipped: no --database-url or PF_DATABASE_URL"
        report["would_back_up"] = [
            str(args.json),
            str(args.sqlite) if args.sqlite.exists() else None,
        ]
        print(json.dumps(report, indent=2, default=str))
        return 0

    if not args.database_url:
        print("--apply needs --database-url or PF_DATABASE_URL", file=sys.stderr)
        return 2
    sources = [args.json] + ([args.sqlite] if args.sqlite.exists() else [])
    report["backups"] = [str(b) for b in backup(sources, args.backup_dir, stamp)]

    from sqlalchemy import create_engine
    from sqlalchemy.orm import Session

    eng = create_engine(args.database_url)
    with Session(eng) as session:
        try:
            counts = apply_plan(session, plan)
            check = validate(session, plan)
            report["written"] = counts
            report["validation"] = check
            if not check["ok"]:
                session.rollback()
                report["result"] = "rolled back: validation failed"
                code = 1
            else:
                session.commit()
                report["result"] = "committed"
                code = 0
        except Exception:
            session.rollback()
            raise
    eng.dispose()

    args.report_dir.mkdir(parents=True, exist_ok=True)
    out = args.report_dir / f"portfolio_v2_import_{stamp}.json"
    out.write_text(json.dumps(report, indent=2, default=str))
    report["report_file"] = str(out)
    print(json.dumps(report, indent=2, default=str))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
