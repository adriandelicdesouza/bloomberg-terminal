"""Portfolio v2 import (#113): dry-run default, idempotent apply, sources untouched.

Plan tests run on the committed seed file with no database. Apply tests need a
disposable Postgres 17 in PF_TEST_DATABASE_URL, because they drop and recreate
the schema.
"""

from __future__ import annotations

import hashlib
import importlib.util
import os
import sys
from decimal import Decimal
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SEED = ROOT / "app" / "migrations" / "data" / "portfolio_v2_seed.json"
SCRIPT = ROOT / "app" / "migrations" / "data" / "import_portfolio_v2.py"
DB_URL = os.environ.get("PF_TEST_DATABASE_URL")


def _load_script():
    spec = importlib.util.spec_from_file_location("import_portfolio_v2", SCRIPT)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = mod  # dataclasses need the module registered
    spec.loader.exec_module(mod)
    return mod


script = _load_script()


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_seed_plan_books_cad_trades_as_usd():
    plan = script.build_plan(script.load_json(SEED), [])
    assert plan.total_json_trades == 71
    assert len(plan.importable) == 71
    assert plan.skipped == []
    assert sorted(t["id"] for t in plan.usd_treated) == ["T030", "T048"]
    assert all(t["listing_ccy"] == "CAD" for t in plan.usd_treated)
    assert plan.errors == []


LIVE = ROOT / "data" / "portfolio_v2.json"


@pytest.mark.skipif(
    not LIVE.exists(), reason="live portfolio file is git-ignored and not in CI"
)
def test_live_plan_has_88_trades_and_matches_live_realized_pnl():
    plan = script.build_plan(script.load_json(LIVE), [])
    assert plan.total_json_trades == 88
    assert len(plan.importable) == 88
    assert plan.errors == []
    avg = sum(plan.realized_avg_cost.values(), Decimal(0))
    # The live API reports realized 4455.719954376223 (GET /api/pf/overview,
    # 2026-12-07).
    assert abs(avg - Decimal("4455.719954376223")) < Decimal("0.000001")


def test_seed_realized_pnl_average_cost_matches_ledger_and_fifo_is_reported():
    plan = script.build_plan(script.load_json(SEED), [])
    avg = sum(plan.realized_avg_cost.values(), Decimal(0))
    fifo = sum(plan.realized_fifo.values(), Decimal(0))
    assert abs(avg - Decimal("2864.645483870967741935483868")) < Decimal("0.000001")
    assert fifo == Decimal("3041.690")
    assert plan.realized_fifo["MCD"] == Decimal("414.56")


def test_seed_net_quantities_match_json_for_every_ticker():
    plan = script.build_plan(script.load_json(SEED), [])
    for ticker, net in plan.json_net.items():
        assert plan.importable_net[ticker] == net


def test_dry_run_is_default_and_writes_nothing(tmp_path, monkeypatch):
    monkeypatch.delenv("PF_DATABASE_URL", raising=False)
    before = _sha(SEED)
    rc = script.main(
        [
            "--json",
            str(SEED),
            "--sqlite",
            str(tmp_path / "none.db"),
            "--backup-dir",
            str(tmp_path / "bk"),
            "--report-dir",
            str(tmp_path / "lg"),
        ]
    )
    assert rc == 0
    assert not (tmp_path / "bk").exists()
    assert not (tmp_path / "lg").exists()
    assert _sha(SEED) == before


def test_apply_without_database_url_refuses(tmp_path, monkeypatch):
    monkeypatch.delenv("PF_DATABASE_URL", raising=False)
    rc = script.main(
        [
            "--apply",
            "--json",
            str(SEED),
            "--sqlite",
            str(tmp_path / "none.db"),
            "--backup-dir",
            str(tmp_path / "bk"),
        ]
    )
    assert rc == 2
    assert not (tmp_path / "bk").exists()


def test_alerts_read_from_sqlite_and_missing_file_is_none(tmp_path):
    import sqlite3

    assert script.load_alerts(tmp_path / "missing.db") == []
    db = tmp_path / "t.db"
    con = sqlite3.connect(db)
    con.execute(
        "CREATE TABLE alerts (id INTEGER PRIMARY KEY, ticker TEXT, condition TEXT, "
        "threshold REAL, active INTEGER)"
    )
    con.execute(
        "INSERT INTO alerts (ticker, condition, threshold, active) VALUES "
        "('ANF','above',150,1)"
    )
    con.commit()
    con.close()
    rows = script.load_alerts(db)
    assert rows[0]["ticker"] == "ANF" and rows[0]["threshold"] == 150


def test_sell_beyond_holding_is_refused():
    seed = {
        "trades": [
            {
                "id": "T000",
                "date": "2026-09-28",
                "ticker": "X",
                "action": "SELL",
                "quantity": 1,
                "fill_price": 10,
            }
        ]
    }
    plan = script.build_plan(seed, [])
    assert plan.errors and "exceeds" in plan.errors[0]


def reset_and_migrate(url: str) -> None:
    """Drop every schema in a disposable database, then migrate to head."""
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    eng = create_engine(url)
    with eng.begin() as conn:
        names = (
            conn.execute(
                text(
                    "SELECT nspname FROM pg_namespace WHERE nspname NOT LIKE 'pg\\_%' "
                    "AND nspname <> 'information_schema'"
                )
            )
            .scalars()
            .all()
        )
        for name in names:
            conn.execute(text(f'DROP SCHEMA "{name}" CASCADE'))
        conn.execute(text("CREATE SCHEMA public"))
    eng.dispose()
    os.environ["DATABASE_URL"] = url
    command.upgrade(Config(str(ROOT / "app" / "migrations" / "alembic.ini")), "head")


@pytest.fixture(scope="module")
def migrated_url():
    if not DB_URL:
        pytest.skip("set PF_TEST_DATABASE_URL to a disposable Postgres 17 database")
    reset_and_migrate(DB_URL)
    yield DB_URL
    reset_and_migrate(DB_URL)  # leave the shared database migrated and empty


@pytest.mark.skipif(not DB_URL, reason="set PF_TEST_DATABASE_URL")
def test_apply_is_idempotent_and_leaves_sources_untouched(migrated_url, tmp_path):
    import sqlite3

    from sqlalchemy import create_engine, text

    src_sqlite = tmp_path / "terminal.db"
    con = sqlite3.connect(src_sqlite)
    con.execute(
        "CREATE TABLE alerts (id INTEGER PRIMARY KEY, ticker TEXT, condition TEXT, "
        "threshold REAL, active INTEGER)"
    )
    con.execute(
        "INSERT INTO alerts (ticker, condition, threshold, active) VALUES "
        "('ANF','above',150,1)"
    )
    con.commit()
    con.close()
    json_copy = tmp_path / "portfolio_v2.json"
    json_copy.write_bytes(SEED.read_bytes())
    before = (_sha(json_copy), _sha(src_sqlite))
    args = [
        "--apply",
        "--database-url",
        migrated_url,
        "--json",
        str(json_copy),
        "--sqlite",
        str(src_sqlite),
        "--backup-dir",
        str(tmp_path / "bk"),
        "--report-dir",
        str(tmp_path / "lg"),
    ]

    assert script.main(args) == 0
    first = sorted((tmp_path / "lg").glob("*.json"))
    assert len(first) == 1

    assert script.main(args) == 0  # second run: nothing new
    eng = create_engine(migrated_url)
    with eng.connect() as c:
        trades = c.execute(text("SELECT count(*) FROM pf.trades")).scalar()
        rules = c.execute(
            text("SELECT count(*), bool_and(NOT enabled) FROM notify.rules")
        ).one()
    eng.dispose()
    assert trades == 71  # same as plan.importable (D48 books CAD listings as USD)
    assert rules == (1, True)  # alerts migrate disabled

    assert (_sha(json_copy), _sha(src_sqlite)) == before  # sources never changed
    assert len(list((tmp_path / "bk").glob("*.json"))) == 2  # one backup per run
